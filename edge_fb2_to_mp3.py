import edge_tts
import asyncio
import argparse
import time
from pathlib import Path
import xml.etree.ElementTree as ET
from tqdm import tqdm
import base64

# ===============================
# CONFIG
# ===============================
VOICE = "ru-RU-DmitryNeural"
BASE_AUDIO_PATH = Path(r"\\HOME7\Audiobooks\AI-voice")
NAMESPACE = {'fb': 'http://www.gribuser.ru/xml/fictionbook/2.0'}
CHUNK_SIZE = 10000  # max chars per chunk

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
    sentences = text.split(". ")  # deterministic split by sentence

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

    # If zipped FB2
    if fb2_path.suffix == ".zip":
        with zipfile.ZipFile(fb2_path, 'r') as z:
            fb2_name = z.namelist()[0]
            data = z.read(fb2_name)
    else:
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
        tree = ET.parse(fb2_path)
    except ET.ParseError as e:
        raise FB2ParseError(f"Invalid FB2 XML: {fb2_path}") from e

    root = tree.getroot()
    title_elem = root.find(".//fb:book-title", NAMESPACE)
    author_elem = root.find(".//fb:author/fb:last-name", NAMESPACE)

    title = title_elem.text.strip() if title_elem is not None and title_elem.text else fb2_path.stem
    author = author_elem.text.strip() if author_elem is not None and author_elem.text else "Unknown"

    sections = root.findall(".//fb:body//fb:section", NAMESPACE)
    if not sections:
        raise FB2Error("No chapters found")

    chapters = []
    for section in sections:
        paragraphs = section.findall(".//fb:p", NAMESPACE)
        text = "\n".join(extract_text(p) for p in paragraphs if extract_text(p))
        if text.strip():
            chapters.append(text)
    return title, author, chapters

# ===============================
# Edge TTS
# ===============================



async def generate_with_progress(text: str, output_path: Path) : 

    communicate = edge_tts.Communicate(text, voice=VOICE)
    total_chars = len(text)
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

            # When loop finishes, ensure progress reaches 100%
            if char_count < total_chars:
                pbar.update(total_chars - char_count)
    print(f"Chapter generated duration={microseconds_to_hms(duration)}") 
    return duration

# ===============================
# generate without progress bar
# ===============================
async def generate(text: str, output_path: Path):
    communicate = edge_tts.Communicate(text, voice=VOICE)
    await communicate.save(str(output_path))


def generate_mp3_blocking(text: str, output_path: Path):
    if not text or not text.strip():
        raise AudioGenerationError("Text is empty")

    try:
        asyncio.run(generate_with_progress(text, output_path))
    except Exception as e:
        raise AudioGenerationError(f"TTS failed generating {output_path}. {e}") from e

def generate_with_retry(text: str, output_path: Path, retries=2):
    
    for attempt in range(1, retries + 2):
        try:
            generate_mp3_blocking(text, output_path)
            return
        except Exception as e:
            print(f"Retry {attempt} failed: {e}")
            time.sleep(1)
            if attempt > retries:
                raise

# ===============================
# Main logic
# ===============================
def run(fb2_path: Path, selected_chunks=None, chunked: bool = False):
    
    if not fb2_path.exists():
        raise FileNotFoundError(f"File not found: {fb2_path}")
    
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
            chunks = split_text_into_chunks(chapter_text)
            all_chunks.extend(chunks)
    else:
        # Each chapter is one "chunk"
        all_chunks = chapters
        
    print(f"Total chunks to generate: {len(all_chunks)}\n")
    
    book_folder = BASE_AUDIO_PATH / safe_folder_name(fb2_path.stem)
    book_folder.mkdir(parents=True, exist_ok=True)

    failed = []
    width = len(str(len(all_chunks)))

    for i, chunk_text in enumerate(all_chunks, 1):
        # Skip if user requested specific chunks
        if selected_chunks and i not in selected_chunks:
            continue

        print(f"Generating chunk {i:0{width}}.mp3  , size={len(chunk_text)} chars, {i}/{len(all_chunks)} ")

        mp3_path = book_folder / f"{i:0{width}}.mp3"
 
        # Resume support: skip existing files
        if mp3_path.exists():
            print(f"Override chunk {i} - {mp3_path} already exists")

        try:
            generate_with_retry(chunk_text, mp3_path)
            time.sleep(0.5)
        except Exception as e:
            print(f"❌ Failed chapter {i}: {e}")
            failed.append(i)
            continue

    if failed:
        print("\n⚠ Failed chapter:", failed)
    else:
        print(f"\n✅ All selected chapter processed successfully to: {book_folder}")

    extract_cover(fb2_path, book_folder)
    
    return book_folder;
# ===============================
# CLI entry point
# ===============================
def main():

    parser = argparse.ArgumentParser(
        description="""
        Convert FB2 to MP3 per chapter or per chunk (~10000 chars/~15min)
        Examples:
          python edge_fb2_to_mp3.py book.fb2            
              - All chapters processed, no chunking (1 file per chapter)
          python edge_fb2_to_mp3.py book.fb2 --chunked 
              - Chapters split into ~10000-char chunks, sequential MP3s
          python edge_fb2_to_mp3.py book.fb2 --chunks 3 5 --chunked
              - Only chunks 3 and 5 are generated
          python edge_fb2_to_mp3.py book.fb2 --chunks 2 4
              - Only chapters 2 and 4 are generated as whole chapters (no chunking)
        """
    )

    parser.add_argument("file", help="Path to FB2 file")

    parser.add_argument(
        "--chunks",
        nargs="+",
        type=int,
        default=None,
        help="List of chunk numbers to convert (1-based)"
    )

    parser.add_argument(
        "--chunked",
        action="store_true",
        help="Split chapters into ~10000-char chunks"
    )

    args = parser.parse_args()
    book_folder = run(Path(args.file), selected_chunks=args.chunks, chunked=args.chunked)

if __name__ == "__main__":
    main()