from time import perf_counter
import client_services as service


def benchmark(mode, paths):
    import torch
    start = perf_counter()
    model = service.AlbumModel(mode)
    size = model.batch_size
    outputs = []
    failures = 0
    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()
    for path in paths:
        try:
            sample = service.read_pixels(path)[1]
        except service.IO_ERRORS:
            continue
        model.batch([sample] * size)
        break
    else:
        raise ValueError('没有可读取的图片。')
    begin = perf_counter()
    inference = 0
    for i in range(0, len(paths), size):
        batch = []
        for path in paths[i:i+size]:
            try:
                batch.append(service.read_pixels(path)[1])
            except service.IO_ERRORS:
                failures += 1
        if batch:
            t = perf_counter()
            outputs.extend(model.batch(batch))
            inference += perf_counter()-t
    elapsed = perf_counter()-begin
    if not outputs:
        raise ValueError('测速图片读取失败。')
    cuda = torch.cuda.is_available()
    return dict(device=torch.cuda.get_device_name() if cuda else 'CPU', version=model.version,
                peak_mib=round(torch.cuda.max_memory_allocated()/1048576) if cuda else None,
                startup=begin-start, batch=size, n=len(outputs), errors=failures,
                seconds=elapsed, inference=inference, per_minute=60*len(outputs)/elapsed,
                precision=sum(x[2]=='precision' for x in outputs)), outputs
