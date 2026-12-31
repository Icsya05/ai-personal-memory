"""Check the frozen Windows bridge's real updater against a disposable vault."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import urllib.request

def main():
    p=argparse.ArgumentParser()
    p.add_argument("bridge",type=Path)
    p.add_argument("--version",required=True)
    args=p.parse_args()
    with tempfile.TemporaryDirectory(prefix="shiyi-frozen-update-") as d:
        child=subprocess.Popen([str(args.bridge.resolve()),"--no-browser","--db",str(Path(d)/"fixture.sqlite3")],
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        timer=threading.Timer(60,child.kill);timer.start()
        try:
            link=child.stdout.readline().decode("utf-8").strip()
            base,key=link.split("#",1)
            for action,method in [("info","GET"),("check","POST")]:
                req=urllib.request.Request(base+"update/"+action,method=method,
                    data=b"{}" if method=="POST" else None,
                    headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"})
                with urllib.request.urlopen(req,timeout=45) as response:
                    result=json.load(response)
                assert result["current"]==args.version and result["enabled"], (action,result)
                print(action, "OK",result["current"],"available:",result["available"])
        finally:
            timer.cancel()
            child.terminate()
            child.wait(timeout=10)
if __name__=="__main__":main()

