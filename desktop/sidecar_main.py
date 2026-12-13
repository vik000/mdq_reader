"""Entry point PyInstaller freezes into the `mdq-reader-sidecar` program (R7.2). All logic is in mdq_reader.sidecar."""
import multiprocessing

from mdq_reader.sidecar import main

if __name__ == "__main__":
    multiprocessing.freeze_support()  # harmless; stops a frozen program re-running itself if anything spawns
    raise SystemExit(main())
