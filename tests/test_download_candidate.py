import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from personal_memory.material_files import download_to_cache

class Response(io.BytesIO):
    def __init__(self,body=b'',status=200,headers=None):
        super().__init__(body);self.status=status;self.headers=headers or {}
    def getheader(self,key,default=None): return self.headers.get(key,default)

class DownloadTests(unittest.TestCase):
    def test_content_addressed_cache_and_digest(self):
        with tempfile.TemporaryDirectory() as d:
            calls=[]
            def open_(u,ip):
                calls.append((u,ip));return Response(b'fixture',headers={'Content-Length':'7'})
            want=hashlib.sha256(b'fixture').hexdigest()
            args=dict(resolve=lambda host:['8.8.8.8'],opener=open_,expected_sha256=want)
            a=download_to_cache("https://example.com/book.zip",Path(d),**args)
            b=download_to_cache("https://example.com/book.zip",Path(d),**args)
            self.assertEqual(a,b);self.assertEqual(a.read_bytes(),b'fixture');self.assertEqual(len(calls),1)
    def test_private_dns_and_redirect_rejected_before_second_request(self):
        with tempfile.TemporaryDirectory() as d:
            calls=[]
            def open_(u,ip):
                calls.append(u);return Response(status=302,headers={'Location':'https://other.test/book'})
            def resolver(host): return ['127.0.0.1'] if host=='other.test' else ['8.8.8.8']
            with self.assertRaises(ValueError):download_to_cache("https://example.com/book",Path(d),resolve=resolver,opener=open_)
            self.assertEqual(calls,['https://example.com/book'])
            with self.assertRaises(ValueError):download_to_cache("https://example.com/book",Path(d),resolve=lambda h:['127.0.0.1'],opener=open_)
            self.assertEqual(len(calls),1)
    def test_download_limits_and_hash_mismatch_never_publish(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for body,headers,max_bytes,expected in [(b'abcdef',{'Content-Length':'100'},5,None),(b'abcdef',{},5,None),(b'abc',{},10,'a'*64)]:
                with self.assertRaises(ValueError):download_to_cache("https://example.com/book",root,
                    resolve=lambda h:['8.8.8.8'],opener=lambda u,ip:Response(body,headers=headers),
                    max_bytes=max_bytes,expected_sha256=expected)
            self.assertEqual(list((root/'objects').iterdir()),[])
            self.assertEqual(list((root/'refs').iterdir()),[])
if __name__=="__main__": unittest.main()
