import edge_tts
import asyncio
import argparse
import time
from pathlib import Path
import xml.etree.ElementTree as ET
from tqdm import tqdm
import base64
from html import unescape
from io import StringIO
import re

import sys
from pathlib import Path
import aiohttp
from edge_tts.exceptions import EdgeTTSException


# ===============================
# CONFIG
# ===============================
VOICE = "ru-RU-DmitryNeural"
# VOICE = "ru-RU-SvetlanaNeural"
BASE_AUDIO_PATH = Path(r"\\HOME7\Audiobooks\AI-voice")
NAMESPACE = {'fb': 'http://www.gribuser.ru/xml/fictionbook/2.0'}
CHUNK_SIZE = 10000  # max chars per chunk
EDGE_RETRIES = 4
EDGE_RETRY_DELAY = 10.0

# ===============================
# Exceptions
# ===============================
class FB2Error(Exception):
    pass

class FB2ParseError(FB2Error):
    pass

class AudioGenerationError(FB2Error):
    pass

# ===============================
# Utilities
# ===============================
import re

def clean_fb2_text(text: str) -> str:
    """
    Clean FB2 text for audiobook generation.
    Removes decorative separators and repeated blank lines.
    """

    # Normalize line endings
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    # Remove decorative separator lines
    separator_pattern = r'''
        ^\s*(
            (\*[\s*]*){3,} |          # *** or * * *
            (~[\s~]*){3,}  |          # ~~~ or ~ ~ ~
            (-[\s-]*){3,}  |          # --- or - - -
            (_[\s_]*){3,}  |          # ___
            (•[\s•]*){3,}  |          # •••
            (=+[\s=]*){3,}            # ===
        )\s*$
    '''

    text = re.sub(separator_pattern, "", text, flags=re.MULTILINE | re.VERBOSE)

    # Remove empty lines with only spaces
    text = re.sub(r'^[ \t]+$', '', text, flags=re.MULTILINE)

    # Collapse multiple blank lines
    text = re.sub(r'\n{3,}', '\n\n', text)

    return text.strip()

def safe_folder_name(name: str) -> str:
    return "".join(c if c.isalnum() or c in "_-" else "_" for c in name)

def extract_text(element):
    return "".join(element.itertext()).strip()

def split_text_into_chunks(text: str, max_length: int = CHUNK_SIZE):
    """Split text into deterministic chunks of ~max_length chars."""
    if len(text) <= max_length:
        return [text.strip()]
    
    chunks = []
    current_chunk = ""
    sentences = re.split(r'(?<=[.!?])\s+', text)  # deterministic split by sentence

    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        sentence = clean_fb2_text(sentence)
        if not sentence.endswith("."):
            sentence += "."
        if len(current_chunk) + len(sentence) < max_length:
            current_chunk += sentence + " "
        else:
            chunks.append(current_chunk.strip())
            current_chunk = sentence + " "
    if current_chunk.strip():
        chunks.append(current_chunk.strip())
    return chunks

def microseconds_to_hms(nanosecond: int) -> str:
    total_seconds = round(nanosecond / 10_000_000)

    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)

    return f"{hours:02}:{minutes:02}:{seconds:02}"

def extract_cover(fb2_path : Path, book_folder : Path):

    data = fb2_path.read_bytes()

    # Parse XML
    root = ET.fromstring(data)

    # Namespace handling
    ns = {'fb2': 'http://www.gribuser.ru/xml/fictionbook/2.0'}

    # Find cover reference
    cover = root.find('.//fb2:coverpage/fb2:image', ns)
    if cover is None:
        print("No cover found")
        return

    href = cover.attrib.get('{http://www.w3.org/1999/xlink}href')
    if not href:
        print("No href found")
        return

    image_id = href.replace("#", "")

    # Find binary with that ID
    for binary in root.findall('.//fb2:binary', ns):
        if binary.attrib.get("id") == image_id:
            img_data = base64.b64decode(binary.text)
            ext = "jpg" if "jpeg" in binary.attrib.get("content-type", "") else "png"
            out_file = book_folder/Path(f"cover.{ext}")
            out_file.write_bytes(img_data)
            print(f"Cover extracted: {out_file}")
            return out_file

    print("Cover binary not found")



# ===============================
# FB2 Parsing
# ===============================
def parse_fb2(fb2_path: Path):
    try:
        # Read file as text
        with open(fb2_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        # Fix HTML entities BEFORE parsing
        content = unescape(content)          # converts &nbsp;, &deg;, etc.
        content = content.replace("\xa0", " ")  # normalize non-breaking space

        # OPTIONAL: remove any remaining unknown entities
        # content = re.sub(r"&[a-zA-Z]+;", "", content)

        # Parse from string instead of file
        tree = ET.parse(StringIO(content))
    except ET.ParseError as e:
        # Extract useful details
        line, column = e.position if hasattr(e, "position") else (None, None)
        error_msg = str(e)

        raise FB2ParseError(
            f"Invalid FB2 XML: {fb2_path}\n"
            f"Error: {error_msg}\n"
            f"Line: {line}, Column: {column}"
        ) from e

    root = tree.getroot()

    # --- Title ---
    title_elem = root.find(".//fb:book-title", NAMESPACE)
    title = (
        title_elem.text.strip()
        if title_elem is not None and title_elem.text
        else fb2_path.stem
    )

    # --- Author (first + last) ---
    first = root.find(".//fb:author/fb:first-name", NAMESPACE)
    last = root.find(".//fb:author/fb:last-name", NAMESPACE)

    author = " ".join(
        part.text.strip()
        for part in (first, last)
        if part is not None and part.text
    ) or "Unknown"

    # --- Only top-level sections (chapters) ---
    bodies = root.findall(".//fb:body", NAMESPACE)
    if not bodies:
        raise FB2Error("No <body> found")

    sections = []
    for body in bodies:
        sections.extend(body.findall("fb:section", NAMESPACE))  # NOT recursive

    if not sections:
        raise FB2Error("No chapters found")

    chapters = []

    for section in sections:
        paragraphs = section.findall(".//fb:p", NAMESPACE)

        texts = []
        for p in paragraphs:
            text = extract_text(p)
            if text:
                texts.append(text)

        chapter_text = "\n".join(texts).strip()

        if chapter_text:
            # optional: clean text for TTS
            chapter_text = clean_fb2_text(chapter_text)
            chapters.append(chapter_text)

    return title, author, chapters

# ===============================
# Edge TTS
# ===============================

import re
from pathlib import Path
from tqdm import tqdm
import edge_tts


async def generate_with_progress_new2(text: str, output_path: Path):

    # Split at commas, preserving the comma at the end of each portion.
    portions = re.findall(r'[^,]+,?|$', text)
    portions = [p for p in portions if p.strip()]

    total_chars = len(text)
    total_portions = len(portions)

    print(f" total_chars={total_chars}")
    print(f" total_portions={total_portions}")
    print(f" output_path={output_path}")

    duration = 0
    char_count = 0

    with open(output_path, "wb") as audio_file:

        with tqdm(
            total=total_chars,
            desc="Generating",
            unit="char",
            position=0,
            ncols=100
        ) as pbar:

            for index, portion in enumerate(portions, start=1):

                print(
                    f"\nPortion {index}/{total_portions}: "
                    f"{portion[:80]}"
                )

                communicate = edge_tts.Communicate(
                    portion,
                    voice=VOICE,
                    max_retries=EDGE_RETRIES,
                    retry_delay=EDGE_RETRY_DELAY
                )

                async for message in communicate.stream():

                    msg_type = message.get("type")

                    if msg_type == "audio":
                        audio_file.write(message["data"])

                    elif msg_type == "SentenceBoundary":
                        duration += message.get("duration", 0)

                char_count += len(portion)
                pbar.update(len(portion))

            if char_count < total_chars:
                pbar.update(total_chars - char_count)

    print(
        f"Chapter generated "
        f"duration={microseconds_to_hms(duration)} "
        f"total_chars={total_chars} "
        f"portions={total_portions}"
    )

    return duration


async def generate_with_progress_new1(text: str, output_path: Path):
    sentences = re.findall(
        r'.+?(?:[.!?…]+["»”\']*|$)',
        text,
        re.DOTALL
    )
    sentences = [s.strip() for s in sentences if s.strip()]

    total_chars = len(text)
    total_sentences = len(sentences)
    duration = 0
    char_count = 0

    print(f" total_chars={total_chars}")
    print(f" total_sentences={total_sentences}")

    with open(output_path, "wb") as audio_file:
        with tqdm(
            total=total_chars,
            desc="Generating",
            unit="char",
            position=0,
            ncols=100
        ) as pbar:

            for index, sentence in enumerate(sentences, start=1):
                
                print(
                    f"\nSentence {index}/{total_sentences}: "
                    f"{sentence[:80]}"
                )
                
                communicate = edge_tts.Communicate(
                    sentence,
                    voice=VOICE,
                    max_retries=EDGE_RETRIES,
                    retry_delay=EDGE_RETRY_DELAY
                )

                try:
                    async for message in communicate.stream():
                        msg_type = message.get("type")

                        if msg_type == "audio":
                            audio_file.write(message["data"])

                        elif msg_type == "SentenceBoundary":
                            duration += message.get("duration", 0)

                finally:
                    print(f"\nClose connection after this sentence."
                    )
                    await communicate.stream().__anext__() if False else None

                char_count += len(sentence)
                pbar.update(len(sentence))

                print(
                    f" Sentence {index}/{len(sentences)} completed"
                )

            if char_count < total_chars:
                pbar.update(total_chars - char_count)

    print(
        f"Chapter generated "
        f"duration={microseconds_to_hms(duration)} "
        f"total_chars={total_chars}"
    )

    return duration

ATTEMPTS = 20

async def generate_with_progress_old(text: str, output_path: Path) : 

    communicate = edge_tts.Communicate(text, voice=VOICE, max_retries=EDGE_RETRIES, retry_delay=EDGE_RETRY_DELAY) 
    total_chars = len(text)
    print(f" total_chars={total_chars}") 
    print(f" output_path={output_path}") 
    # Open file for writing
    duration = 0
    with open(output_path, "wb") as audio_file:
        # Character-based progress bar
        with tqdm(total=total_chars, desc="Generating", unit="char", position=0, ncols=100) as pbar:
            char_count = 0

            async for message in communicate.stream():
                
                msg_type = message.get("type")

                if msg_type == "audio":
                    audio_file.write(message["data"])

                elif msg_type == "SentenceBoundary":
                    duration += message.get("duration", 0)
                    # increment bar by characters in sentence
                    sentence_text = message.get("text", "")
                    increment = len(sentence_text)
                    char_count += increment
                    pbar.update(increment)
                    await asyncio.sleep(3)

            # When loop finishes, ensure progress reaches 100%
            if char_count < total_chars:
                pbar.update(total_chars - char_count)
    print(f"Chapter generated duration={microseconds_to_hms(duration)} total_chars={total_chars}") 
    return duration


async def synthesize_with_progress(text: str, target: Path) -> bool:

    was_retried = False
    partial = target.with_suffix(".part")
    total_chars = len(text)

    for attempt in range(1, ATTEMPTS + 1):

        partial.unlink(missing_ok=True)

        try:
            communicate = edge_tts.Communicate(
                text,
                voice=VOICE,
                max_retries=EDGE_RETRIES,
                retry_delay=EDGE_RETRY_DELAY
            )

            char_count = 0
            duration = 0

            with tqdm(
                total=total_chars,
                desc="Generating",
                unit="char",
                position=0,
                ncols=100
            ) as pbar:

                with partial.open("wb") as f:

                    async for chunk in communicate.stream():

                        if chunk["type"] == "audio":
                            f.write(chunk["data"])

                        elif chunk["type"] == "SentenceBoundary":

                            duration += chunk.get("duration", 0)

                            increment = len(chunk.get("text", ""))
                            char_count += increment

                            pbar.update(increment)

                # Complete progress bar
                if char_count < total_chars:
                    pbar.update(total_chars - char_count)

            # Append generated audio
            with partial.open("rb") as src, target.open("ab") as dst:
                dst.write(src.read())

            partial.unlink()

            print(
                f"Chapter generated "
                f"duration={microseconds_to_hms(duration)} "
                f"total_chars={total_chars}"
            )

            return was_retried

        except (EdgeTTSException, aiohttp.ClientError,
                TimeoutError, OSError) as exc:

            partial.unlink(missing_ok=True)

            if attempt == ATTEMPTS:
                raise RuntimeError(
                    f"TTS failed after {ATTEMPTS} attempts: "
                    f"{partial.name}: {exc!r}"
                ) from exc

            print(
                f"\nretry {partial.name} "
                f"({attempt}/{ATTEMPTS}): {exc!r} "
                f"wait {2**attempt} sec.\n"
            )

            was_retried = True
            await asyncio.sleep(2**attempt)

    return was_retried



async def synthesize(text: str, target: Path) -> bool:
    was_retried = False
    partial = target.with_suffix(".part")

    for attempt in range(1, ATTEMPTS + 1):

        try:
            await edge_tts.Communicate(text, VOICE).save(str(partial))

            # Append generated audio to target
            with partial.open("rb") as src, target.open("ab") as dst:
                dst.write(src.read())

            partial.unlink()

            return was_retried

        except (EdgeTTSException, aiohttp.ClientError, TimeoutError) as exc:
            partial.unlink(missing_ok=True)

            if attempt == ATTEMPTS:
                raise RuntimeError(
                    f"TTS failed after {ATTEMPTS} attempts: "
                    f"{partial.name}: {exc!r}"
                ) from exc

            print(
                f"\nretry   {partial.name} "
                f"({attempt}/{ATTEMPTS}): {exc!r} "
                f"wait {8 * attempt} sec.\n"
            )

            was_retried = True
            await asyncio.sleep(2**attempt)

    return was_retried

async def generate_with_chunk(text: str, output_path: Path):


    print(f"output_path={output_path}")

    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Start with an empty output file
    output_path.write_bytes(b"")
    
    total_chars = len(text)

    print(f"total_chars={total_chars}")
    # Generate audio for this sentence
    was_retried = await synthesize_with_progress(text, output_path)



async def generate_with_progress_sentenced(text: str, output_path: Path):

    total_chars = len(text)

    print(f"total_chars={total_chars}")
    print(f"output_path={output_path}")

    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Split text into sentences
    sentences = re.split(r'(?<=[.!?])\s+', text)
    sentences = [s.strip() for s in sentences if s.strip()]

    # Start with an empty output file
    # truncates the file to zero bytes before generating audio.
    output_path.write_bytes(b"")

    # Progress bar
    with tqdm(
        total=len(sentences),
        desc="Generating audio",
        unit="sentence",
        dynamic_ncols=True
    ) as pbar:

        for number, sentence in enumerate(sentences, start=1):

            pbar.set_postfix(
                chars=len(sentence),
                refresh=True
            )

            # print( f"\n{number:04d}. {sentence[:80]} sentence length: {len(sentence)}")
            

            # Generate audio for this sentence
            was_retried = await synthesize(sentence, output_path)

            pbar.update(1)

            # print(f"File exists: {output_path.exists()} was_retried={was_retried}")
            

            # Wait before starting the next sentence
            if number < len(sentences):

                sec = 120 if was_retried else 3

                pbar.set_postfix_str(f"waiting {sec}s")
                await asyncio.sleep(sec)
  

# ===============================
# Main logic
# ===============================
async def run(fb2_path: Path, selected_chunks=None, chunked: bool = False, chunk_size:int=CHUNK_SIZE, audio_path=BASE_AUDIO_PATH, sentenced: bool=False):
    
    if not audio_path.exists():
        raise FileNotFoundError(f"Audio path not found: {audio_path}")
    
    if not fb2_path.exists():
        raise FileNotFoundError(f"FB2 file not found: {fb2_path}")
    
    if fb2_path.suffix.lower() != ".fb2":
        raise ValueError(f"Invalid file type, must be .fb2: {fb2_path}")
    
    if not VOICE:
        raise AudioGenerationError("Voice not configured")

    title, author, chapters = parse_fb2(fb2_path)
    print(f"\nBook: {title}")
    print(f"Author: {author}")
    print(f"Total chapters: {len(chapters)}\n")
    
    # Prepare chunks
    all_chunks = []
    if chunked:
        for chapter_text in chapters:
            chunks = split_text_into_chunks(chapter_text, chunk_size)
            all_chunks.extend(chunks)
    else:
        # Each chapter is one "chunk"
        all_chunks = chapters
        
    print(f"Total chunks to generate: {len(all_chunks)}\n")
    
    book_folder = audio_path / safe_folder_name(fb2_path.stem)
    book_folder.mkdir(parents=True, exist_ok=True)

    failed = []
    width = len(str(len(all_chunks)))

    for i, chunk_text in enumerate(all_chunks, 1):
        # Skip if user requested specific chunks
        if selected_chunks and i not in selected_chunks:
            continue

        print(f"Generating chunk {i:0{width}}.mp3  , size={len(chunk_text)} chars, {i}/{len(all_chunks)} ")

        mp3_path = book_folder / f"{i:0{width}}.mp3"
 
        # Resume support: Show that we Override existing files
        if mp3_path.exists():
            print(f"Override chunk {i} - {mp3_path} already exists")

        try:
            if sentenced:
                await generate_with_progress_sentenced(chunk_text, mp3_path)
            else:    
                await generate_with_chunk(chunk_text, mp3_path)
            await asyncio.sleep(10)
        except Exception as e:
            print(f"❌ Failed chapter {i}: {e}")
            failed.append(i)
            continue

    if failed:
        print("\n⚠ Failed chapter(s):", failed)
    else:
        print(f"\n✅ All selected chapter processed successfully to: {book_folder}")

    extract_cover(fb2_path, book_folder)
    
    return book_folder

    
async def process_directory(
    source_dir: Path,
    chunked: bool,
    selected_chunks,
    audio_path: Path,
    chunk_size:int=CHUNK_SIZE,
    sentenced: bool = False,
    recursive: bool = False,
    skip_existing: bool = False,
):
    if recursive:
        fb2_files = sorted(source_dir.rglob("*.fb2"))
    else:
        fb2_files = sorted(source_dir.glob("*.fb2"))

    if not fb2_files:
        print(f"No FB2 files found in {source_dir}")
        return

    print(f"\nFound {len(fb2_files)} FB2 files\n")

    success = 0
    failed = []

    for index, fb2 in enumerate(fb2_files, 1):

        print("=" * 80)
        print(f"[{index}/{len(fb2_files)}] {fb2.name}")
        print("=" * 80)

        book_folder = audio_path / safe_folder_name(fb2.stem)

        if skip_existing:
            mp3s = list(book_folder.glob("*.mp3"))
            if mp3s:
                print(f"Skipping (already converted): {fb2.name}")
                success += 1
                continue

        try:
            await run(
                fb2,
                selected_chunks=selected_chunks,
                chunked=chunked,
                chunk_size=chunk-size,
                audio_path=audio_path,
                sentenced=sentenced
            )
            success += 1

        except Exception as e:
            print(f"FAILED: {fb2.name}")
            print(e)
            failed.append(fb2)

    print("\n")
    print("=" * 80)
    print("Conversion finished")
    print("=" * 80)
    print(f"Successful : {success}")
    print(f"Failed     : {len(failed)}")

    if failed:
        print("\nFailed books:")
        for f in failed:
            print(f"  {f}")    


# ===============================
# CLI entry point
# ===============================


def main():

    parser = argparse.ArgumentParser(
        description=r"""
Convert FB2 books to MP3.

Examples:

Single file:
    python edge_fb2_to_mp3.py book.fb2

Single file with chunking:
    python edge_fb2_to_mp3.py book.fb2 --chunked

Convert all FB2 files in folder:
    python edge_fb2_to_mp3.py "\\HOME7\Books"

Convert all FB2 files recursively:
    python edge_fb2_to_mp3.py "\\HOME7\Books" --recursive

Skip already converted books:
    python edge_fb2_to_mp3.py "\\HOME7\Books" --recursive --skip-existing
"""
    )

    parser.add_argument(
        "source",
        type=Path,
        help="FB2 file or directory containing FB2 files"
    )

    parser.add_argument(
        "--chunks",
        nargs="+",
        type=int,
        default=None,
        help="List of chapter/chunk numbers to convert (1-based)"
    )

    parser.add_argument(
        "--chunked",
        action="store_true",
        help="Split chapters into ~10000-character chunks"
    )

    parser.add_argument(
        "--chunk_size",
        type=int,
        default=CHUNK_SIZE,
        help="Maximum characters per chunk (default: {CHUNK_SIZE})"
    )

    parser.add_argument(
        "--sentenced",
        action="store_true",
        help="Process chunk by sentenced"
    )
    
    parser.add_argument(
        "--recursive",
        action="store_true",
        help="Search subdirectories for FB2 files"
    )

    parser.add_argument(
        "--skip-existing",
        action="store_true",
        help="Skip books that already contain MP3 files"
    )

    parser.add_argument(
        "--dest",
        type=Path,
        default=BASE_AUDIO_PATH,
        help=f"Destination folder (default: {BASE_AUDIO_PATH})"
    )

    parser.add_argument(
        "--voice",
        type=str,
        default="ru-RU-DmitryNeural",
        help=f"Edge voice (default: ru-RU-DmitryNeural)"
    )
    
    args = parser.parse_args()
    
    print(f"parse_args:{args}")
    
    # return

    # Create destination folder if it does not exist
    args.dest.mkdir(parents=True, exist_ok=True)

    if args.source.is_file():

        asyncio.run(
            run(
                args.source,
                selected_chunks=args.chunks,
                chunked=args.chunked,
                chunk_size=args.chunk_size,
                sentenced=args.sentenced,
                audio_path=args.dest
            )
        )

    elif args.source.is_dir():

        asyncio.run(
            process_directory(
                source_dir=args.source,
                chunked=args.chunked,
                selected_chunks=args.chunks,
                audio_path=args.dest,
                chunk_size=args.chunk_size,
                recursive=args.recursive,
                skip_existing=args.skip_existing
            )
        )

    else:
        parser.error(f"Source does not exist: {args.source}")



  
if __name__ == "__main__":
    main()