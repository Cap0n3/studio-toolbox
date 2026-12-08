# Studio Toolbox

## Project overview

A lightweight macOS desktop application for quickly converting audio files and extracting audio from online videos through a simple, modern, and intuitive graphical interface.

The application acts as a graphical frontend for existing CLI tools. Its architecture should be modular and extensible, so that additional tools and features can be integrated later without significant architectural changes.

The application is initially intended for personal use.

## Technology stack

- **Python** as the primary programming language.
- **PySide6 (Qt Widgets)** for the graphical user interface.
- **QProcess** for asynchronous execution of external CLI tools.
- **FFmpeg and ffprobe** for audio processing and analysis.
- **yt-dlp** for downloading and extracting audio from online videos.
- **uv** for Python dependency and project management.
- **Homebrew** for system dependency management.
- **QSettings** for persistent user preferences.
- **pytest** for automated testing.

## Constraints

- The application must run locally, without a web server, REST API, or database.

## Project documents

- `docs/product/`: scope, requirements, and roadmap (owned by the product-manager agent).
- `docs/architecture/`: architecture overview and decision records (owned by the software-architect agent).
