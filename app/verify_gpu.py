"""Verify actual CUDA forward/backward/optimizer work; uses synthetic tensors."""
import json
import time
from pathlib import Path
import torch
import torchvision
from torchvision.models import resnet18

def main():
    if not torch.cuda.is_available():
        raise RuntimeError('CUDA不可用，GPU验证未通过')
    torch.manual_seed(42)
    device = torch.device('cuda:0')
    model = resnet18(weights=None, num_classes=7).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=.0003)
    x = torch.randn(4, 3, 224, 224, device=device)
    y = torch.tensor([0,1,2,3], device=device)
    before = model.fc.weight.detach().clone()
    torch.cuda.reset_peak_memory_stats()
    torch.cuda.synchronize()
    start = time.perf_counter()
    for _ in range(3):
        optimizer.zero_grad()
        loss = torch.nn.functional.cross_entropy(model(x), y)
        loss.backward()
        optimizer.step()
    torch.cuda.synchronize()
    assert torch.isfinite(loss)
    assert not torch.equal(before, model.fc.weight)
    model.eval()
    with torch.no_grad():
        assert model(x).shape == (4,7)
    result = dict(status='PASS', purpose='synthetic GPU plumbing test, not task performance', torch=torch.__version__, torchvision=torchvision.__version__, cuda_runtime=torch.version.cuda, gpu=torch.cuda.get_device_name(0), batch=4, steps=3, elapsed_seconds=round(time.perf_counter()-start,3), peak_allocated_mib=round(torch.cuda.max_memory_allocated()/2**20,1), final_loss=float(loss.detach().cpu()))
    Path(__file__).with_name('gpu-verification.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False))

if __name__ == '__main__':
    main()
