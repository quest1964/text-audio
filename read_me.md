# FB2 to MP3 Audiobook Converter

A Python command-line utility that converts FictionBook (FB2) e-books into MP3 audio files using Microsoft Edge Text-to-Speech.

The program extracts book information and chapter text, optionally splits long chapters into smaller chunks, generates MP3 files, displays conversion progress, and extracts the book cover image.

## Features

- Reads FB2 e-book files.
- Extracts book title, author, and chapter text.
- Supports Russian Microsoft Edge neural voices.
- Converts chapters into MP3 files.
- Optionally splits long chapters into smaller chunks.
- Configurable chunk size.
- Displays character-level progress during audio generation.
- Retries failed Edge TTS requests with exponential backoff.
- Saves audio using temporary `.part` files before appending it to the output.
- Extracts the FB2 cover image.
- Supports processing individual books or entire directories.
- Supports recursive directory scanning.
- Allows selecting specific output chunks.

## Requirements

- Python 3.11 recommended.
- Internet connection (Edge TTS uses Microsoft's online service).
- Windows, Linux, or another Python-compatible operating system.

### Python packages

Install the required dependencies:

```bash
pip install edge-tts aiohttp tqdm
```

## Configuration

The following settings are defined near the beginning of `edge_fb2_to_mp3.py`:

```python
VOICE = "ru-RU-DmitryNeural"

# Alternative Russian voice:
# VOICE = "ru-RU-SvetlanaNeural"

BASE_AUDIO_PATH = Path(r"\\HOME7\Audiobooks\AI-voice")

CHUNK_SIZE = 10000
ATTEMPTS = 10
```

| Setting | Description |
|---|---|
| `VOICE` | Default Microsoft Edge neural voice |
| `BASE_AUDIO_PATH` | Default destination directory |
| `CHUNK_SIZE` | Default maximum chunk length in characters |
| `ATTEMPTS` | Maximum number of synthesis attempts |

The voice and destination directory can also be overridden through command-line arguments.

## Usage

### 1. Convert a single FB2 book

```bash
python edge_fb2_to_mp3.py book.fb2
```

Each chapter is converted into a separate MP3 file.

### 2. Convert with chunking

```bash
python edge_fb2_to_mp3.py book.fb2 --chunked
```

Long chapters are split into smaller pieces, approximately up to the configured chunk size.

### 3. Specify chunk size

```bash
python edge_fb2_to_mp3.py book.fb2 --chunked --chunk_size 5000
```

The chunk size is measured in characters.

The default is 10,000 characters.

### 4. Convert selected chunks only

```bash
python edge_fb2_to_mp3.py book.fb2 --chunked --chunks 1 3 5
```

Only the specified numbered output chunks are generated.

Chunk numbering starts at 1 and applies to the complete output sequence.

### 5. Convert all books in a directory

```bash
python edge_fb2_to_mp3.py "C:\Books"
```

Only FB2 files directly inside the specified directory are processed.

### 6. Search subdirectories recursively

```bash
python edge_fb2_to_mp3.py "C:\Books" --recursive
```

All FB2 files in the directory tree are processed.

### 7. Skip books that already have MP3 files

```bash
python edge_fb2_to_mp3.py "C:\Books" --recursive --skip-existing
```

Books with existing MP3 files in their output folder are skipped.

**Note:** The current implementation checks whether at least one MP3 file exists. It does not verify that the entire book has been converted.

### 8. Specify output directory

```bash
python edge_fb2_to_mp3.py book.fb2 --dest "D:\Audiobooks"
```

### 9. Select a different voice

```bash
python edge_fb2_to_mp3.py book.fb2 --voice ru-RU-SvetlanaNeural
```

### 10. Combine options

```bash
python edge_fb2_to_mp3.py "C:\Books" ^
    --recursive ^
    --chunked ^
    --chunk_size 8000 ^
    --voice ru-RU-DmitryNeural ^
    --dest "D:\Audiobooks"
```

For Linux, use `\` instead of `^` for multiline commands, or enter the command on one line.

## Command-line options

| Option | Description |
|---|---|
| `source` | Required FB2 file or source directory |
| `--chunks N [N ...]` | Select numbered output chunks |
| `--chunked` | Split chapters into smaller chunks |
| `--chunk_size N` | Maximum characters per chunk; default 10,000 |
| `--recursive` | Search subdirectories for FB2 files |
| `--skip-existing` | Skip books with existing MP3 files |
| `--dest PATH` | Destination directory |
| `--voice NAME` | Microsoft Edge TTS voice |

Run the following command to display all available options:

```bash
python edge_fb2_to_mp3.py --help
```

## Output structure

Each book gets its own output directory, based on the source FB2 filename.

For example:

```text
AI-voice/
    Book_Name/
        1.mp3
        2.mp3
        3.mp3
        cover.jpg
```

When chunk numbering requires multiple digits, filenames are zero-padded:

```text
AI-voice/
    Book_Name/
        01.mp3
        02.mp3
        03.mp3
        ...
        cover.jpg
```

Each MP3 contains one chapter or one chapter fragment, depending on whether chunking is enabled.

## Text processing

Before synthesis, the program:

1. Normalizes line endings.
2. Removes decorative separator lines.
3. Removes unnecessary blank lines.
4. Extracts paragraph text from FB2 chapters.
5. Splits long chapters at sentence boundaries when chunking is enabled.

## Audio generation and error handling

Audio is generated using `edge_tts.Communicate`.

The program streams audio data instead of waiting for the entire synthesis operation to finish.

During synthesis:

- A progress bar displays processed characters.
- Audio is written to a temporary `.part` file.
- If synthesis succeeds, the temporary file is appended to the target MP3.
- If synthesis fails, the temporary file is removed.
- Failed requests are retried using exponential backoff.

The maximum number of attempts is controlled by `ATTEMPTS`.

## Troubleshooting

### Edge TTS connection failures

If you see errors such as:

```text
ConnectionClosedBeforeAudio
```

or:

```text
WebSocket connection closed
```

Possible causes include temporary network problems or Microsoft Edge TTS service interruptions.

The program automatically retries failed requests.

### Voice problems

Try another supported Russian neural voice:

```bash
python edge_fb2_to_mp3.py book.fb2 --voice ru-RU-SvetlanaNeural
```

### XML parsing errors

Some FB2 files contain malformed XML or non-standard entities.

Check the source file if the program reports an XML parsing error.

### Existing MP3 files

Normal conversion overwrites existing numbered MP3 files. Use `--chunks` to regenerate selected parts of a book.

## Limitations

- An internet connection is required for Edge TTS synthesis.
- The program does not merge chapters into a single audiobook MP3.
- The `--skip-existing` option currently checks for the presence of MP3 files, not conversion completeness.
- Output filenames are based on the source FB2 filename.
- Voice availability and service reliability depend on Microsoft Edge TTS.

## Example

Convert all books in a network folder, recursively, using Russian Dmitry voice and 10,000-character chunks:

```bash
python edge_fb2_to_mp3.py "\\HOME7\Books" ^
    --recursive ^
    --chunked ^
    --chunk_size 10000 ^
    --voice ru-RU-DmitryNeural ^
    --dest "\\HOME7\Audiobooks\AI-voice"
```
