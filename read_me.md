B2 to MP3 Converter (Edge TTS)

Convert .fb2 books to MP3 audiobooks using Microsoft Edge Neural voices. Supports optional chunking, per-chunk conversion, and resume functionality.

Features

Convert FB2 books to MP3 with high-quality Edge Neural voices (ru-RU-DmitryNeural by default).

Optional chunking: split chapters into ~10,000-character chunks for smoother TTS generation.

Sequential MP3 filenames: 01.mp3, 02.mp3, … across all chapters/chunks.

Resume support: skips already generated MP3 files.

Retry logic: automatically retries failed TTS generations.

Optional selection of specific chunks to convert.

Requirements
Python (tested with version 3.11.5)
install:  pip install edge-tts tqdm 
edge-tts (tested with version 7.2.7)
tqdm (tested with version 4.67.3)

Usage
python edge_fb2_to_mp3.py <file.fb2> [--chunked] [--chunks 1 3 5]

Arguments

<file.fb2> — path to the FB2 book file.
--chunked — split chapters into ~10,000-character chunks (optional).
--chunks — specify which chunks/chapter to generate (1-based). Example: --chunks 1 3 5.

Examples


 `python edge_fb2_to_mp3.py book.fb2`                   - All chapters processed, **no chunking** (1 file per chapter)                
 `python edge_fb2_to_mp3.py --chunked`                  - Chapters split into ~10000-char chunks, sequential MP3s                     
 `python edge_fb2_to_mp3.py --chunks 3 5 --chunked` - Only **chunks 3 and 5** are generated                                       
 `python edge_fb2_to_mp3.py --chunks 2 4`              - Only **chapters 2 and 4** are generated as **whole chapters** (no chunking) 

Notes

Deterministic chunk splitting ensures chunk numbers remain the same across multiple runs.

Each chunk or chapter is processed sequentially to prevent file locks.

Edge Neural TTS may require internet connection.

License

MIT License.
