"""Isolated CPU microbenchmark using synthetic vectors. No network or storage."""
import statistics
import time
import numpy as np
from personal_memory.index import cosine_distance, native_distance


def measure(metric, records, query):
    times=[]
    for _ in range(5):
        t=time.perf_counter()
        scores=np.array([metric(item,query) for item in records])
        times.append(1000*(time.perf_counter()-t))
    print(metric.__name__,round(statistics.median(times),2),"ms")
    return scores


if __name__=="__main__":
    samples=np.random.default_rng(42).normal(size=(3000,384)).astype("<f4")
    records=[r.tobytes() for r in samples]
    old=measure(cosine_distance,records,records[0])
    native=native_distance(np)
    new=measure(native,records,records[0])
    assert native(bytes(8),bytes(8))==native(bytes(8),bytes(12))==2
    assert np.max(abs(old-new))<1e-12
    assert np.array_equal(old.argsort()[:20],new.argsort()[:20])
    print("same top 20, max absolute error",np.max(abs(old-new)))
