"""List matching InternScenes repository paths or fetch one exact file."""
import argparse
from pathlib import Path

REPO = "InternRobotics/InternScenes"

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--search", metavar="SUBSTRING")
    group.add_argument("--download", metavar="REPO_PATH")
    parser.add_argument("--output", type=Path, default=Path("data/internscenes"))
    parser.add_argument("--revision", default="main")
    args = parser.parse_args()
    from huggingface_hub import HfApi, hf_hub_download

    if args.download:
        print(hf_hub_download(REPO, args.download, repo_type="dataset",
                              revision=args.revision, local_dir=args.output))
        return
    files = HfApi().list_repo_files(REPO, repo_type="dataset", revision=args.revision)
    for path in files:
        if args.search.casefold() in path.casefold():
            print(path)

if __name__ == "__main__":
    main()
