"""Download the separator's official, checksum-verified files with safe resume."""

import fcntl
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from install_quality import download
from audio_separator.separator import Separator


class ResumableSeparator(Separator):
    def download_file_if_not_exists(self, url, output_path, verify_checksum=False):
        sha = self.get_model_checksums().get(Path(output_path).name) if verify_checksum else None
        download(url, output_path, sha=sha)


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".installation.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        separator = ResumableSeparator(
            model_file_dir=str(directory), info_only=True, log_level=logging.ERROR
        )
        separator.download_model_files("model_bs_roformer_ep_317_sdr_12.9755.ckpt")
    print("Separatore e configurazione verificati.", flush=True)
