from http.server import BaseHTTPRequestHandler
import json,sys,os,base64,re,tempfile
sys.path.insert(0,os.path.dirname(__file__))
from engine import parse_guide,render,upload_blob,compress_to_cap
class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            n=int(self.headers.get("content-length",0)); req=json.loads(self.rfile.read(n) or b"{}")
            if req.get("url"):
                guide=parse_guide(req["url"].strip())
            else:
                colors=[]
                for line in (req.get("manual") or "").splitlines():
                    p=[x.strip() for x in line.split("|")]
                    if len(p)>=3: colors.append({"name":p[0],"why":p[1],"image":p[2]})
                guide={"title":req.get("title") or "Shoe Color Guide","url":"https://shoematch.io","colors":colors,"avoid":[],"hero":colors[0]["image"] if colors else ""}
            data,meta=render(guide)
            slug=re.sub(r"[^a-z0-9]+","-",guide["title"].lower()).strip("-")[:60] or "short"
            url=None
            try: url=upload_blob(data,f"shorts/{slug}.mp4")
            except Exception: url=None
            if url:
                body=json.dumps({"url":url,"delivery":"vercel-blob",**meta}).encode()
            else:
                # No Blob store connected yet: fall back to capped base64 so tool still works,
                # but flag it so dashboard/user knows quality was reduced for delivery.
                if len(data)>3150000:
                    tmp=tempfile.mkdtemp(prefix="shorts-cap-"); src=os.path.join(tmp,"in.mp4")
                    open(src,"wb").write(data); small=compress_to_cap(src,tmp)
                    data=open(small,"rb").read(); meta["bytes"]=len(data)
                    meta["delivery"]="base64-capped (Blob store connect করলে full quality)"
                else:
                    meta["delivery"]="base64"
                body=json.dumps({"mp4":base64.b64encode(data).decode(),**meta}).encode()
            code=200
        except Exception as e:
            body=json.dumps({"error":str(e)}).encode(); code=500
        self.send_response(code); self.send_header("content-type","application/json"); self.end_headers(); self.wfile.write(body)
