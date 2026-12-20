import hmac
import json
import os
import secrets
import sys
import time
import uuid
from urllib.parse import quote

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from flask import Flask, abort, jsonify, redirect, render_template_string, request, session, url_for

PASSWORD = os.environ.get("OFF_PASSWORD", "")
if not PASSWORD:
    sys.exit("ต้องตั้งค่า OFF_PASSWORD")

BUCKET = os.environ.get("R2_BUCKET", "off-files")
s3 = boto3.client(
    "s3",
    endpoint_url=os.environ["R2_ENDPOINT"],
    aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
    aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
    region_name="auto",
    config=Config(signature_version="s3v4"),
)

ALLOWED_EXT = {".mp4", ".mov"}
MAX_MB = 100

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = MAX_MB * 1024 * 1024


def put_job(job):
    s3.put_object(
        Bucket=BUCKET,
        Key=f"jobs/{job['id']}.json",
        Body=json.dumps(job).encode("utf-8"),
        ContentType="application/json",
    )


def get_job(jid):
    try:
        obj = s3.get_object(Bucket=BUCKET, Key=f"jobs/{jid}.json")
        return json.loads(obj["Body"].read())
    except ClientError:
        return None


def logged_in():
    return session.get("ok") is True


def output_name(orig):
    """ชื่อไฟล์ดาวน์โหลด เช่น 816703408.118806.mp4 -> naniaflowframe-816703408.118806.mp4"""
    base = os.path.splitext(orig or "")[0]
    for ch in '\\/:*?"<>|':
        base = base.replace(ch, "_")
    base = "".join(c for c in base if c.isprintable()).strip()[:100] or "video"
    return f"naniaflowframe-{base}.mp4"


PAGE = """
<!doctype html><html lang="th"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>OpenFlowFrames</title>
<link href="https://fonts.googleapis.com/css2?family=Mitr:wght@400;600&display=swap" rel="stylesheet">
<style>
*{box-sizing:border-box}
body{margin:0;min-height:100vh;font-family:"Mitr",system-ui,sans-serif;color:#6b4a6b;
background:linear-gradient(160deg,#ffe4ef 0%,#f3e8ff 50%,#dff7ee 100%);display:flex;align-items:center;justify-content:center;padding:20px}
.card{width:100%;max-width:400px;background:#fff9fc;border-radius:32px;padding:30px 24px;box-shadow:0 12px 0 #f9c6dd,0 20px 40px rgba(200,140,190,.25);border:3px solid #ffd6e8}
h1{font-size:24px;margin:0 0 4px;color:#d6539a;text-align:center}
.sub{color:#a583a5;font-size:14px;margin:0 0 22px;text-align:center}
label.drop{display:block;border:3px dashed #f5b5d5;border-radius:22px;padding:26px 16px;text-align:center;cursor:pointer;background:#fff;color:#b07aa8}
label.drop input{display:none}
.fname{margin-top:8px;font-size:14px;color:#8b5fb5;word-break:break-all}
.opts{display:flex;gap:12px;margin:18px 0}
.opt{flex:1}.opt input{display:none}
.opt span{display:block;text-align:center;padding:12px;border-radius:999px;background:#fff;border:2px solid #e9d5ff;cursor:pointer;font-weight:600;color:#9b6bb8}
.opt input:checked+span{background:linear-gradient(135deg,#ffb3d9,#d9b8ff);border-color:#ffb3d9;color:#fff}
input[type=password]{width:100%;padding:14px 16px;border-radius:999px;border:2px solid #f5c6e0;background:#fff;color:#6b4a6b;font-size:16px;margin-bottom:14px;font-family:inherit}
button{width:100%;padding:15px;border:0;border-radius:999px;background:linear-gradient(135deg,#ff9ccc,#c9a6ff);color:#fff;font-size:17px;font-weight:600;cursor:pointer;box-shadow:0 6px 0 #e58ab8;font-family:inherit}
button:disabled{opacity:.6}
.err{background:#ffe0ea;color:#c2185b;padding:10px 14px;border-radius:16px;font-size:14px;margin-bottom:14px}
.terms{color:#b07aa8;font-size:12px;margin-top:16px;text-align:center;line-height:1.5}
</style></head><body>
<div class="card">
<h1>OpenFlowFrames</h1>
<p class="sub">เพิ่มเฟรมให้คลิปให้ลื่นขึ้น</p>
{% if request.args.get('err') %}<div class="err">{{ request.args.get('err') }}</div>{% endif %}
{% if not logged %}
<form method="post" action="/login">
<input type="password" name="pw" placeholder="รหัสผ่าน" required>
<button>เข้าสู่ระบบ</button>
</form>
{% else %}
<form method="post" action="/upload" enctype="multipart/form-data" id="f">
<label class="drop">
<input type="file" name="video" accept="video/mp4,video/quicktime" required id="v">
<div>แตะเพื่อเลือกคลิป (mp4 หรือ mov ไม่เกิน 100MB)</div>
<div class="fname" id="fn">ยังไม่ได้เลือกไฟล์</div>
</label>
<div class="opts">
<label class="opt"><input type="radio" name="factor" value="2" checked><span>x2</span></label>
<label class="opt"><input type="radio" name="factor" value="4"><span>x4</span></label>
</div>
<button id="b">เริ่มประมวลผล</button>
</form>
<p class="terms">ห้ามอัปโหลดเนื้อหาที่ผิดกฎหมายหรือไม่เหมาะสม ผู้ดูแลมีสิทธิ์ลบไฟล์ได้ทุกเมื่อ<br>ไฟล์จะถูกลบอัตโนมัติหลัง 7 วัน</p>
{% endif %}
</div>
<script>
const v=document.getElementById('v');
if(v){
v.addEventListener('change',()=>{document.getElementById('fn').textContent=v.files[0]?v.files[0].name:'ยังไม่ได้เลือกไฟล์';});
document.getElementById('f').addEventListener('submit',()=>{const b=document.getElementById('b');b.disabled=true;b.textContent='กำลังอัปโหลด...';});
}
</script>
</body></html>
"""

JOB_PAGE = """
<!doctype html><html lang="th"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>สถานะงาน</title>
<link href="https://fonts.googleapis.com/css2?family=Mitr:wght@400;600&display=swap" rel="stylesheet">
<style>
*{box-sizing:border-box}
body{margin:0;min-height:100vh;font-family:"Mitr",system-ui,sans-serif;color:#6b4a6b;background:linear-gradient(160deg,#ffe4ef 0%,#f3e8ff 50%,#dff7ee 100%);display:flex;align-items:center;justify-content:center;padding:20px;overflow-x:hidden}
.blob{position:fixed;border-radius:50%;filter:blur(40px);opacity:.5;pointer-events:none}
.b1{width:260px;height:260px;background:#ffc2e2;top:-60px;left:-80px}
.b2{width:220px;height:220px;background:#d8c2ff;bottom:-60px;right:-60px}
.stage{position:relative;z-index:1;display:flex;align-items:center;justify-content:center;width:100%;max-width:860px}
.card{width:100%;max-width:420px;flex-shrink:0;background:rgba(255,255,255,.88);border-radius:32px;padding:28px 24px;text-align:center;box-shadow:0 20px 50px rgba(200,140,190,.25);border:2px solid #fff}
h2{margin:6px 0 2px;font-size:22px;color:#d6539a}
.sub{color:#a583a5;font-size:14px;margin:0 0 18px;min-height:20px}
.bad{color:#c2185b}
.ring{width:150px;height:150px;margin:6px auto 4px;border-radius:50%;background:conic-gradient(#ffb3d9 calc(var(--p)*1%),#fde7f3 0);display:flex;align-items:center;justify-content:center;transition:background .4s}
.ring span{width:118px;height:118px;border-radius:50%;background:#fff;display:flex;align-items:center;justify-content:center;font-size:24px;font-weight:600;color:#c46aa6}
.pvbtn{width:100%;padding:14px;margin-top:16px;border:2px solid #e9d5ff;border-radius:999px;background:#fff;color:#9b6bb8;font-size:16px;font-weight:600;font-family:inherit;cursor:pointer}
.pvbtn:disabled{opacity:.45;cursor:not-allowed}
a.btn{display:block;padding:15px;border-radius:999px;background:linear-gradient(135deg,#ff9ccc,#c9a6ff);color:#fff;text-decoration:none;font-weight:600;margin-top:12px;box-shadow:0 6px 0 #e58ab8}
a.back{display:block;margin-top:16px;color:#b07aa8;font-size:14px;text-decoration:none}

.panel{background:#fff9fc;border-radius:28px;border:2px solid #fff;box-shadow:0 20px 50px rgba(200,140,190,.25);overflow:hidden;display:flex;flex-direction:column}
.phead{display:flex;align-items:center;justify-content:space-between;padding:14px 18px;border-bottom:1px solid #fde7f3}
.phead b{color:#d6539a;font-size:16px;font-weight:600}
.phead button{border:0;background:#fde7f3;color:#c46aa6;border-radius:999px;padding:6px 14px;font-family:inherit;cursor:pointer}
.pbody{flex:1;display:flex;align-items:center;justify-content:center;background:#fde7f3;min-height:200px;padding:12px}
.pbody img,.pbody video{max-width:100%;max-height:70vh;border-radius:16px;display:none;background:#000}
.pnote{font-size:12px;color:#b59ab5;margin:0;padding:10px 16px;text-align:center}

/* คอมพิวเตอร์: แผงขยายออกทางขวา ทำให้กรอบเลื่อนไปทางซ้าย */
@media (min-width:900px){
  .panel{width:0;opacity:0;margin-left:0;transition:width .45s cubic-bezier(.2,.8,.2,1),opacity .3s,margin .45s;min-width:0}
  .stage.open .panel{width:440px;opacity:1;margin-left:24px}
  .panel .pbody{min-width:400px}
}
/* โทรศัพท์: แผงเลื่อนขึ้นมาจากด้านล่าง */
@media (max-width:899px){
  .panel{position:fixed;left:0;right:0;bottom:0;top:auto;height:82vh;border-radius:28px 28px 0 0;z-index:10;transform:translateY(105%);transition:transform .45s cubic-bezier(.2,.8,.2,1)}
  .stage.open .panel{transform:translateY(0)}
  .pbody{align-items:center}
  .pbody img,.pbody video{max-height:60vh}
}
</style></head><body>
<div class="blob b1"></div><div class="blob b2"></div>
<div class="stage" id="stage">
  <div class="card">
    <h2 id="st">กำลังตรวจสอบ</h2>
    <p class="sub" id="msg"></p>
    <div class="ring" id="ring" style="--p:0"><span id="pct">0%</span></div>
    <button class="pvbtn" id="openPv" disabled>ดูตัวอย่าง</button>
    <a class="btn" id="dl" href="#" style="display:none">ดาวน์โหลดวิดีโอ</a>
    <a class="back" href="/">อัปโหลดคลิปใหม่</a>
  </div>
  <aside class="panel" id="panel">
    <div class="phead"><b>ตัวอย่าง</b><button id="closePv">ปิด</button></div>
    <div class="pbody">
      <img id="pvimg" alt="" onerror="$('pnote').textContent='ยังไม่มีภาพตัวอย่าง รอสักครู่'">
      <video id="pv" controls playsinline preload="metadata"></video>
    </div>
    <p class="pnote" id="pnote">ภาพจะอัปเดตระหว่างทำงาน</p>
  </aside>
</div>
<script>
const jid="{{ jid }}";
const TITLE={pending:"อยู่ในคิวแล้ว",running:"กำลังทำให้ลื่นขึ้น",done:"เสร็จแล้ว",error:"ไม่สำเร็จ"};
const $=id=>document.getElementById(id);
let state=null, lastImg=0, videoSet=false;
function setPct(p){$('ring').style.setProperty('--p',p);$('pct').textContent=p+'%';}
function openPanel(){$('stage').classList.add('open');refreshPreview(true);}
function closePanel(){$('stage').classList.remove('open');}
$('openPv').addEventListener('click',openPanel);
$('closePv').addEventListener('click',closePanel);
function refreshPreview(force){
  if(!$('stage').classList.contains('open') || !state) return;
  if(state.status==='done'){
    $('pvimg').style.display='none';
    const v=$('pv');
    if(!videoSet){v.src='/stream/'+jid;videoSet=true;}
    v.style.display='block';
    $('pnote').textContent='คลิปผลลัพธ์';
    return;
  }
  $('pv').style.display='none';
  if(state.has_preview && (force || Date.now()-lastImg>4000)){
    lastImg=Date.now();
    $('pvimg').style.display='block';
    $('pvimg').src='/preview/'+jid+'?t='+Date.now();
    $('pnote').textContent='ภาพจะอัปเดตระหว่างทำงาน';
  }else if(!state.has_preview){
    $('pnote').textContent='ยังไม่มีภาพตัวอย่าง รอสักครู่';
  }
}
async function poll(){
  let j;
  try{
    const r=await fetch('/status/'+jid,{cache:'no-store'});
    if(!r.ok){$('st').textContent='เกิดข้อผิดพลาด';$('msg').textContent='ลองเข้าสู่ระบบใหม่อีกครั้ง';$('msg').className='sub bad';return;}
    j=await r.json();
  }catch(e){setTimeout(poll,5000);return;}
  state=j;
  $('st').textContent=TITLE[j.status]||j.status;
  $('msg').textContent=j.status==='pending'?'คลิปของคุณถูกรับแล้ว จะเริ่มเมื่อเครื่องประมวลผลพร้อม':j.msg;
  $('msg').className=j.status==='error'?'sub bad':'sub';
  setPct(j.pct||0);
  $('openPv').disabled=!(j.has_preview||j.status==='done');
  $('openPv').textContent=j.status==='done'?'ดูคลิปผลลัพธ์':'ดูตัวอย่าง';
  refreshPreview(false);
  if(j.status==='done'){
    setPct(100);
    $('dl').href='/download/'+jid;$('dl').style.display='block';
    $('msg').textContent='เสร็จแล้ว กดดูหรือดาวน์โหลดได้เลย';
    $('openPv').disabled=false;
    return;
  }
  if(j.status==='error'){return;}
  setTimeout(poll,3000);
}
poll();
</script></body></html>
"""


@app.route("/")
def index():
    return render_template_string(PAGE, logged=logged_in())


@app.route("/login", methods=["POST"])
def login():
    if hmac.compare_digest(request.form.get("pw", ""), PASSWORD):
        session["ok"] = True
        return redirect(url_for("index"))
    return redirect(url_for("index", err="รหัสผ่านไม่ถูกต้อง"))


@app.route("/upload", methods=["POST"])
def upload():
    if not logged_in():
        abort(403)
    f = request.files.get("video")
    if not f or not f.filename:
        return redirect(url_for("index", err="ไม่พบไฟล์"))
    orig = os.path.basename(f.filename)
    ext = os.path.splitext(orig)[1].lower()
    if ext not in ALLOWED_EXT:
        return redirect(url_for("index", err="รองรับเฉพาะ mp4 หรือ mov"))
    factor = 4 if request.form.get("factor") == "4" else 2

    jid = uuid.uuid4().hex
    input_key = f"uploads/{jid}{ext}"
    s3.upload_fileobj(f.stream, BUCKET, input_key)
    put_job({
        "id": jid, "status": "pending", "msg": "รอคิว", "pct": 0, "has_preview": False,
        "factor": factor, "input": input_key, "created": time.time(),
        "orig_name": orig,
    })
    return redirect(url_for("job", jid=jid))


@app.route("/job/<jid>")
def job(jid):
    if not logged_in():
        abort(403)
    if get_job(jid) is None:
        abort(404)
    return render_template_string(JOB_PAGE, jid=jid)


@app.route("/status/<jid>")
def status(jid):
    if not logged_in():
        abort(403)
    j = get_job(jid)
    if j is None:
        abort(404)
    return jsonify(status=j["status"], msg=j["msg"],
                   pct=j.get("pct", 0), has_preview=j.get("has_preview", False))


@app.route("/preview/<jid>")
def preview(jid):
    if not logged_in():
        abort(403)
    url = s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": BUCKET, "Key": f"previews/{jid}.jpg", "ResponseContentType": "image/jpeg"},
        ExpiresIn=300,
    )
    return redirect(url)


@app.route("/stream/<jid>")
def stream(jid):
    if not logged_in():
        abort(403)
    j = get_job(jid)
    if j is None or j["status"] != "done":
        abort(404)
    url = s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": BUCKET, "Key": f"outputs/{jid}.mp4",
                "ResponseContentType": "video/mp4",
                "ResponseContentDisposition": "inline"},
        ExpiresIn=3600,
    )
    return redirect(url)


@app.route("/download/<jid>")
def download(jid):
    if not logged_in():
        abort(403)
    j = get_job(jid)
    if j is None or j["status"] != "done":
        abort(404)
    fname = output_name(j.get("orig_name", ""))
    url = s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": BUCKET, "Key": f"outputs/{jid}.mp4",
                "ResponseContentType": "video/mp4",
                "ResponseContentDisposition": f"attachment; filename*=UTF-8''{quote(fname)}"},
        ExpiresIn=3600,
    )
    return redirect(url)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
