"""Install the exact public encoder files expected by the team baseline."""
import hashlib
from importlib.util import find_spec
from pathlib import Path
import sys


def encoder_ready(directory, expected_hash):
    weight = directory/'model.safetensors'
    auxiliary = ('config.json','preprocessor_config.json','tokenizer_config.json','spiece.model','tokenizer.json')
    if not weight.is_file() or not all((directory/name).is_file() for name in auxiliary):
        return False
    with weight.open('rb') as handle:
        return hashlib.file_digest(handle,'sha256').hexdigest()==expected_hash


if __name__=='__main__':
    if sys.argv[1]=='check-pytorch':
        raise SystemExit(0 if all(find_spec(x) for x in ('torch','torchvision')) else 1)
    if sys.argv[1]!='download-model':
        raise ValueError('Unknown setup action')
    directory = Path(__file__).resolve().parent.parent/'runtime/siglip-base-patch16-224'
    expected = '2c63cb7d1f2e95ba501893cbb8faeb4ea9a3af295498d35097126228659c2af8'
    if not encoder_ready(directory,expected):
        from huggingface_hub import snapshot_download
        snapshot_download(repo_id='google/siglip-base-patch16-224',
                          revision='7fd15f0689c79d79e38b1c2e2e2370a7bf2761ed',
                          local_dir=directory,allow_patterns=['*.json','spiece.model','model.safetensors'])
        if not encoder_ready(directory,expected):
            raise ValueError('The downloaded files do not match the team base version.')
    print('Verified the local SigLIP model and tokenizer files.')
