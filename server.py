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

BUCKET = os.environ.get("R2_BUCKET", "off-files")
s3 = boto3.client(
    "s3",
    endpoint_url=os.environ["R2_ENDPOINT"],
    aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
    aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
    region_name="auto",
    config=Config(signature_version="s3v4"),
)


def parse_users():
    users = {}
    for pair in os.environ.get("USERS", "").split(";"):
        if "=" in pair:
            name, pw = pair.split("=", 1)
            name, pw = name.strip(), pw.strip()
            if name and pw:
                users[name] = pw
    return users


USERS = parse_users()
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")
if not USERS and not ADMIN_PASSWORD:
    sys.exit("ต้องตั้งค่า USERS หรือ ADMIN_PASSWORD")

ALLOWED_EXT = {".mp4", ".mov"}
MAX_MB = 100

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = MAX_MB * 1024 * 1024


def get_json(key):
    try:
        return json.loads(s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())
    except ClientError:
        return None


def get_job(jid):
    return get_json(f"jobs/{jid}.json")


def put_job(job):
    s3.put_object(Bucket=BUCKET, Key=f"jobs/{job['id']}.json",
                  Body=json.dumps(job).encode("utf-8"), ContentType="application/json")


def list_jobs():
    out = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix="jobs/"):
        for o in page.get("Contents", []):
            j = get_json(o["Key"])
            if j:
                out.append(j)
    return out


def worker_status():
    w = get_json("worker/status.json") or {}
    online = time.time() - w.get("ts", 0) < 60
    return {"online": online,
            "state": w.get("state", "offline") if online else "offline",
            "job": w.get("job") if online else None}


def logged_in():
    return session.get("user") is not None


def is_admin():
    return session.get("admin") is True


def authenticate(pw):
    if ADMIN_PASSWORD and hmac.compare_digest(pw, ADMIN_PASSWORD):
        return "admin", True
    for name, p in USERS.items():
        if hmac.compare_digest(pw, p):
            return name, False
    return None, False


def make_rates(all_jobs):
    rates, allr = {}, []
    for j in all_jobs:
        if j.get("status") == "done" and j.get("proc_sec") and j.get("duration"):
            r = j["proc_sec"] / j["duration"]
            rates.setdefault(j.get("factor", 2), []).append(r)
            allr.append(r)
    return rates, allr


def est_seconds(j, rates, allr):
    dur = j.get("duration") or 60
    f = j.get("factor", 2)
    lst = rates.get(f)
    if lst:
        ratio = sum(lst) / len(lst)
    elif allr:
        ratio = (sum(allr) / len(allr)) * f / 2
    else:
        ratio = 0.5 * f
    return dur * ratio


def output_name(orig):
    base = os.path.splitext(orig or "")[0]
    for ch in '\\/:*?"<>|':
        base = base.replace(ch, "_")
    base = "".join(c for c in base if c.isprintable()).strip()[:100] or "video"
    return f"naniaflowframe-{base}.mp4"


BASE = """
*{box-sizing:border-box}
body{font-family:'Mitr',system-ui,sans-serif;background:linear-gradient(160deg,#fde8f4 0%,#f1e6ff 55%,#e6f7f1 100%);background-attachment:fixed;min-height:100vh;color:#6b4a6b}
button{border:0;cursor:pointer;font-family:inherit}
.btnp{display:block;width:100%;padding:15px;border-radius:999px;background:linear-gradient(135deg,#ff9ccc,#c9a6ff);color:#fff;font-size:17px;font-weight:600;box-shadow:0 10px 24px rgba(214,83,154,.3);text-decoration:none;text-align:center;margin-top:12px}
.btnp:disabled{opacity:.6}
.card{background:#fff9fc;border-radius:32px;padding:28px 24px;box-shadow:0 20px 50px rgba(200,140,190,.25);border:3px solid #ffd6e8}
.box{margin-top:18px;background:#fff9fc;border-radius:28px;padding:18px;border:3px solid #ffd6e8}
.qhead{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:8px}
.qhead b{color:#d6539a;font-weight:600;font-size:16px}
.wk{font-size:12px;padding:4px 10px;border-radius:999px;white-space:nowrap}
.wk.on{background:#dff7ee;color:#2e8b6a}
.wk.off{background:#ffe0ea;color:#c2185b}
ul{list-style:none;margin:0;padding:0;max-height:260px;overflow:auto}
li{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:9px 6px;border-bottom:1px solid #fdf0f7;font-size:13px}
li.mine{background:#fff0f7;border-radius:12px}
.qi{display:flex;flex-direction:column;min-width:0}
.qn{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:200px}
.qm{font-size:11px;color:#b59ab5}
li button{width:auto;background:#ffe0ea;color:#c2185b;border-radius:999px;padding:5px 12px;font-size:12px}
.empty{color:#b59ab5;justify-content:center}
.toast{position:fixed;left:50%;bottom:24px;transform:translate(-50%,140px);padding:12px 22px;border-radius:999px;color:#fff;transition:transform .35s;z-index:99;font-size:15px}
.toast.show{transform:translate(-50%,0)}
.toast.ok{background:#2e8b6a}
.toast.bad{background:#c2185b}

.sanrio-sparkles{position:fixed;inset:0;pointer-events:none;z-index:0;overflow:hidden;background-image:radial-gradient(#fff 1.2px,transparent 1.2px),radial-gradient(#f5b9dc 1px,transparent 1px);background-size:34px 34px,57px 57px;background-position:0 0,18px 22px;opacity:.42}
.sanrio-orb{position:fixed;border-radius:50%;filter:blur(2px);pointer-events:none;z-index:0;opacity:.72}
.sanrio-orb.pink{width:240px;height:240px;background:#ffd4e9;top:-90px;left:-80px}
.sanrio-orb.purple{width:280px;height:280px;background:#ded0ff;right:-110px;bottom:-110px}
.sanrio-wrap{position:relative;z-index:2}
.sanrio-banner{position:relative;overflow:hidden;margin:0 0 18px;padding:22px 24px;border:2px solid rgba(255,255,255,.9);border-radius:30px;background:linear-gradient(115deg,rgba(255,240,248,.96),rgba(242,233,255,.96));box-shadow:0 14px 35px rgba(174,119,174,.14);min-height:142px}
.sanrio-banner:before,.sanrio-banner:after{content:"";position:absolute;border-radius:50%;pointer-events:none}
.sanrio-banner:before{width:150px;height:150px;right:-28px;top:-62px;background:rgba(255,255,255,.48)}
.sanrio-banner:after{width:95px;height:95px;right:76px;bottom:-62px;background:rgba(255,190,221,.3)}
.banner-copy{position:relative;z-index:2;max-width:68%}
.banner-kicker{font-size:10px;letter-spacing:2px;text-transform:uppercase;color:#ad83bd;font-weight:600}
.banner-title{font-size:23px;line-height:1.2;font-weight:600;color:#bd6fa4;margin:7px 0}
.banner-desc{font-size:12px;color:#9b7c9e;line-height:1.6}
.sanrio-sticker{position:absolute;right:12px;bottom:3px;width:132px;height:132px;border:0;z-index:2;filter:drop-shadow(0 8px 10px rgba(130,91,145,.16))}
.sanrio-sticker iframe{width:100%;height:100%;border:0;background:transparent}
.sanrio-float{position:fixed;z-index:1;pointer-events:none;font-size:28px;opacity:.78;filter:drop-shadow(0 4px 5px rgba(190,120,180,.12));animation:floaty 5s ease-in-out infinite}
.sanrio-float.f1{top:18%;left:4%}.sanrio-float.f2{top:62%;right:4%;animation-delay:-2s}.sanrio-float.f3{bottom:8%;left:12%;animation-delay:-3s}
@keyframes floaty{0%,100%{transform:translateY(0) rotate(-7deg)}50%{transform:translateY(-12px) rotate(7deg)}}
.card,.box,.main,.panel,.row,.mcard{position:relative;z-index:2}
.card{backdrop-filter:blur(12px)}
.btnp{transition:transform .2s,box-shadow .2s}
.btnp:hover{transform:translateY(-2px);box-shadow:0 13px 27px rgba(214,83,154,.35)}
.drop{transition:transform .2s,border-color .2s}
.drop:hover{transform:translateY(-2px);border-color:#d8a9f2!important}

.sanrio-gif-gallery{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin:0 0 18px}
.sanrio-gif-tile{position:relative;overflow:hidden;min-height:104px;border:2px solid rgba(255,255,255,.95);border-radius:20px;background:linear-gradient(145deg,#fff1f8,#f1eaff);box-shadow:0 8px 22px rgba(174,119,174,.12)}
.sanrio-gif-tile iframe{display:block;width:100%;height:118px;border:0;background:transparent}
.sanrio-gif-label{display:block;padding:5px 8px 8px;text-align:center;color:#a77da9;font-size:10px;letter-spacing:.3px}
.sanrio-gif-gallery.compact{max-width:380px;margin:14px auto 4px}
.sanrio-gif-gallery.compact .sanrio-gif-tile{min-height:82px}
.sanrio-gif-gallery.compact iframe{height:88px}
@media(max-width:560px){.sanrio-gif-gallery{gap:7px}.sanrio-gif-tile{min-height:86px;border-radius:15px}.sanrio-gif-tile iframe{height:94px}.sanrio-gif-label{font-size:9px;padding:4px}}
@media(prefers-reduced-motion:reduce){.sanrio-gif-tile iframe{visibility:visible}}


/* Deluxe stationery-style illustrations: embedded SVGs, no image host required */
.static-art-strip{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin:0 0 18px}
.static-art-card{position:relative;min-height:112px;display:flex;align-items:center;justify-content:center;overflow:hidden;border:1px solid rgba(255,255,255,.95);border-radius:22px;background:linear-gradient(145deg,#fffafd,#f4edff);box-shadow:0 9px 24px rgba(176,126,181,.11)}
.static-art-card:nth-child(2){background:linear-gradient(145deg,#f6f0ff,#fff0f7)}
.static-art-card:nth-child(3){background:linear-gradient(145deg,#fff4f8,#f1f8ff)}
.static-art-card svg{width:100%;height:108px;max-width:145px;overflow:visible;filter:drop-shadow(0 7px 8px rgba(150,105,155,.12));animation:artBob 4.5s ease-in-out infinite}
.static-art-card:nth-child(2) svg{animation-delay:-1.4s}
.static-art-card:nth-child(3) svg{animation-delay:-2.7s}
.static-art-card span{position:absolute;left:0;right:0;bottom:5px;text-align:center;font-size:9px;letter-spacing:1.4px;color:#b28caf;text-transform:uppercase}
@keyframes artBob{0%,100%{transform:translateY(2px) rotate(-2deg)}50%{transform:translateY(-6px) rotate(2deg)}}
@keyframes twinkle{0%,100%{opacity:.3;transform:scale(.8) rotate(0)}50%{opacity:1;transform:scale(1.15) rotate(18deg)}}
@keyframes drift{0%{transform:translate3d(0,0,0)}50%{transform:translate3d(10px,-15px,0)}100%{transform:translate3d(0,0,0)}}
.sanrio-sparkles:after{content:"✦  ·  ♡  ·  ✧  ·  ✿  ·  ✦";position:absolute;inset:8% 4% auto;text-align:center;word-spacing:42px;font-size:18px;letter-spacing:18px;color:rgba(205,145,194,.38);animation:twinkle 5s ease-in-out infinite}
.sanrio-orb{animation:drift 11s ease-in-out infinite}
.sanrio-orb.purple{animation-delay:-5s}
.sanrio-banner{isolation:isolate}
.sanrio-banner .banner-copy{animation:bannerIn .8s cubic-bezier(.2,.8,.2,1) both}
@keyframes bannerIn{from{opacity:0;transform:translateY(12px)}to{opacity:1;transform:translateY(0)}}
.card,.box,.result-card,.row{box-shadow:0 18px 44px rgba(183,128,180,.14),0 3px 10px rgba(255,255,255,.75) inset}
.sanrio-gif-tile{transition:transform .25s ease,box-shadow .25s ease}
.sanrio-gif-tile:hover,.static-art-card:hover{transform:translateY(-4px) rotate(-.5deg);box-shadow:0 14px 28px rgba(174,119,174,.2)}
.ring{box-shadow:0 0 0 8px rgba(255,255,255,.6),0 12px 28px rgba(206,135,190,.12)}
.ring span{box-shadow:0 3px 12px rgba(195,135,185,.1)}
.btnp{position:relative;overflow:hidden}
.btnp:after{content:"";position:absolute;top:-60%;left:-45%;width:32%;height:220%;transform:rotate(25deg);background:rgba(255,255,255,.28);transition:left .6s ease}
.btnp:hover:after{left:120%}
@media(max-width:560px){.static-art-strip{gap:7px}.static-art-card{min-height:88px;border-radius:16px}.static-art-card svg{height:84px}.static-art-card span{font-size:8px;letter-spacing:.8px}}
@media(prefers-reduced-motion:reduce){.static-art-card svg,.sanrio-sparkles:after,.sanrio-orb,.sanrio-banner .banner-copy{animation:none!important}.sanrio-gif-tile,.static-art-card{transition:none!important}}

.page-foot{text-align:center;color:#b99bb8;font-size:11px;margin:18px 0 4px;letter-spacing:.4px}
.page-foot span{color:#d47eae}
.result-card{max-width:520px;margin:0 auto;text-align:center}
.result-art{height:190px;position:relative;display:flex;align-items:center;justify-content:center;margin:-8px 0 10px}
.result-art .halo{width:150px;height:150px;border-radius:50%;background:linear-gradient(135deg,#ffd5e9,#e4d7ff);box-shadow:0 0 0 16px rgba(255,255,255,.55),0 18px 45px rgba(189,130,185,.2)}
.result-art iframe{position:absolute;width:190px;height:190px;border:0}
.result-meta{display:flex;justify-content:center;gap:8px;flex-wrap:wrap;margin:14px 0}
.result-pill{padding:7px 13px;border-radius:999px;background:#fff0f7;color:#ad70a5;font-size:12px}
.result-actions{display:grid;gap:9px;margin-top:18px}
.btn-secondary{display:block;padding:12px;border-radius:999px;border:2px solid #ead8f6;background:#fff;color:#9c78b5;text-decoration:none;font-weight:600}
@media(max-width:560px){.sanrio-float{font-size:21px}.sanrio-banner{padding:18px 17px;min-height:128px}.banner-title{font-size:19px}.banner-copy{max-width:70%}.sanrio-sticker{width:108px;height:108px;right:4px}.result-art{height:160px}}
@media(prefers-reduced-motion:reduce){.sanrio-float,.btnp{animation:none;transition:none}}

"""

COMMON = """
function toast(msg,ok){
  let t=document.getElementById('toast');
  if(!t){t=document.createElement('div');t.id='toast';document.body.appendChild(t);}
  t.textContent=msg;
  t.className='toast show '+(ok?'ok':'bad');
  clearTimeout(window._tt);
  window._tt=setTimeout(function(){t.className='toast';},2600);
}
function fmtSec(s){
  if(!s) return '-';
  if(s<60) return Math.round(s)+' วินาที';
  return Math.floor(s/60)+' นาที '+Math.round(s%60)+' วินาที';
}
function setWorker(w){
  const wk=document.getElementById('wk');
  if(!wk) return;
  wk.textContent=w.online?(w.state==='busy'?'เครื่องออนไลน์ กำลังทำงาน':'เครื่องออนไลน์ พร้อมทำงาน'):'เครื่องปิดอยู่ งานจะรอในคิว';
  wk.className='wk '+(w.online?'on':'off');
}
async function cancelJob(id,after){
  if(!confirm('ยืนยันการลบงานนี้ใช่ไหม? ลบแล้วกู้คืนไม่ได้')) return;
  try{
    const r=await fetch('/cancel/'+id,{method:'POST'});
    const j=await r.json().catch(function(){return {};});
    if(r.ok){
      toast('ลบงานเรียบร้อยแล้ว',true);
      if(after) after(id);
    }else{
      toast(j.msg||'ลบไม่สำเร็จ',false);
    }
  }catch(e){
    toast('เชื่อมต่อเซิร์ฟเวอร์ไม่ได้',false);
  }
}
function renderQueue(box,q,opts){
  opts=opts||{};
  box.innerHTML='';
  if(!q.items.length){
    const li=document.createElement('li');li.className='empty';li.textContent='ตอนนี้ไม่มีงานในคิว';box.appendChild(li);
  }
  q.items.forEach(function(it,i){
    const li=document.createElement('li');
    if(it.mine) li.className='mine';
    const info=document.createElement('div');info.className='qi';
    const n=document.createElement('span');n.className='qn';n.textContent=(i+1)+'. '+it.name;
    const s=document.createElement('span');s.className='qm';
    let t=(it.status==='running'?'กำลังทำ '+it.pct+'%':'รอคิว');
    if(it.duration) t+=' · ยาว '+Math.round(it.duration)+' วินาที';
    if(it.eta_sec) t+=' · เสร็จประมาณ '+fmtSec(it.eta_sec);
    if(it.mine) t+=' · ของคุณ';
    s.textContent=t;
    info.appendChild(n);info.appendChild(s);
    li.appendChild(info);
    if(it.can_delete){
      const b=document.createElement('button');b.textContent='ลบ';
      b.onclick=function(){cancelJob(it.id,opts.after);};
      li.appendChild(b);
    }
    box.appendChild(li);
  });
}
"""


PAGE = """
<!doctype html><html lang="th"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>OpenFlowFrames</title>
<link href="https://fonts.googleapis.com/css2?family=Mitr:wght@400;600&display=swap" rel="stylesheet">
<style>{{ base|safe }}
body{display:flex;justify-content:center;align-items:flex-start;padding:24px 20px}
.wrap{width:100%;max-width:400px}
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
.err{background:#ffe0ea;color:#c2185b;padding:10px 14px;border-radius:16px;font-size:14px;margin-bottom:14px}
.terms{color:#b07aa8;font-size:12px;margin-top:16px;text-align:center;line-height:1.5}
.nav{display:flex;justify-content:space-between;font-size:13px;margin-top:14px}
.nav a{color:#b07aa8;text-decoration:none}
</style></head><body>
<div class="sanrio-sparkles"></div><div class="sanrio-orb pink"></div><div class="sanrio-orb purple"></div>
<div class="sanrio-float f1">✿</div><div class="sanrio-float f2">♡</div><div class="sanrio-float f3">✦</div>
<div class="wrap sanrio-wrap">
<div class="sanrio-banner">
  <div class="banner-copy"><div class="banner-kicker">♡ Sanrio little studio ♡</div><div class="banner-title">Sweet frames, lovely days</div><div class="banner-desc">A little magic for every video · My Melody &amp; Kuromi edition</div></div>
  <div class="sanrio-sticker"><iframe src="https://tenor.com/embed/16074493694275332878" title="My Melody and Kuromi animated sticker" loading="lazy" allowtransparency="true"></iframe></div>
</div>

<div class="static-art-strip" aria-label="Decorative pastel illustrations">
  <div class="static-art-card">
    <svg viewBox="0 0 150 112" role="img" aria-label="Pastel bunny illustration">
      <ellipse cx="75" cy="94" rx="39" ry="7" fill="#e9d9f0"/>
      <path d="M52 45C37 8 43 2 56 12c10 8 13 20 15 31M91 43c4-36 18-43 22-28 3 12-5 25-13 34" fill="#ffd7e8" stroke="#d99abf" stroke-width="2.5" stroke-linecap="round"/>
      <path d="M54 43c-5-22-4-30 2-26 6 4 9 16 10 27M96 43c4-23 11-30 13-21 2 8-4 17-9 24" fill="#fff4f8"/>
      <circle cx="75" cy="62" r="31" fill="#fff8fb" stroke="#e8b5d1" stroke-width="2.5"/>
      <circle cx="64" cy="61" r="2.8" fill="#70566e"/><circle cx="86" cy="61" r="2.8" fill="#70566e"/>
      <ellipse cx="55" cy="70" rx="6" ry="3.5" fill="#f5b4d0"/><ellipse cx="95" cy="70" rx="6" ry="3.5" fill="#f5b4d0"/>
      <path d="M72 70q3 4 6 0" fill="none" stroke="#a9789d" stroke-width="2" stroke-linecap="round"/>
      <path d="M97 39q12-13 22-2q-3 14-17 13q-9-2-5-11" fill="#ef9dc7" stroke="#d783b1" stroke-width="1.5"/>
      <circle cx="109" cy="42" r="3" fill="#fff2fa"/>
      <path d="M28 32l3 6 6 3-6 3-3 6-3-6-6-3 6-3z" fill="#e8b9f2"/>
    </svg><span>sweet bunny</span>
  </div>
  <div class="static-art-card">
    <svg viewBox="0 0 150 112" role="img" aria-label="Lavender jester kitten illustration">
      <ellipse cx="75" cy="94" rx="39" ry="7" fill="#e4d9f3"/>
      <path d="M49 45Q26 20 39 10q15-7 27 22Q82 4 101 12q15 8-1 34" fill="#51445f" stroke="#392f48" stroke-width="2.5"/>
      <path d="M39 12q-3-10 7-8q8 2 12 17M101 14q8-13 14-5q4 8-7 18" fill="#d8c2f4" stroke="#51445f" stroke-width="2"/>
      <circle cx="75" cy="63" r="31" fill="#f8f4ff" stroke="#b8a2d7" stroke-width="2.5"/>
      <path d="M57 61q7-9 14 0M80 61q7-9 14 0" fill="none" stroke="#55465e" stroke-width="2.5" stroke-linecap="round"/>
      <ellipse cx="55" cy="71" rx="6" ry="3.5" fill="#e8b8dc"/><ellipse cx="95" cy="71" rx="6" ry="3.5" fill="#e8b8dc"/>
      <path d="M72 73q3 3 6 0" fill="none" stroke="#80658f" stroke-width="2" stroke-linecap="round"/>
      <path d="M72 29l4-8 4 8-4 5z" fill="#ffb9dc" stroke="#fff" stroke-width="1"/>
      <path d="M109 39l3 6 6 3-6 3-3 6-3-6-6-3 6-3z" fill="#d5c0f3"/>
    </svg><span>midnight cutie</span>
  </div>
  <div class="static-art-card">
    <svg viewBox="0 0 150 112" role="img" aria-label="Pastel candy and stars illustration">
      <path d="M75 28c-18-17-39 5-21 22l21 22 21-22c18-17-3-39-21-22" fill="#ffc7e2" stroke="#e69dc6" stroke-width="2"/>
      <path d="M75 39c-10-10-22 2-12 12l12 12 12-12c10-10-2-22-12-12" fill="#fff5fb"/>
      <path d="M30 68l8-13 8 13-8 13z" fill="#d8c6fa" stroke="#b6a0e0" stroke-width="2"/>
      <path d="M112 69l7-12 7 12-7 12z" fill="#ffe2a9" stroke="#e6c27f" stroke-width="2"/>
      <path d="M31 27l3 7 7 3-7 3-3 7-3-7-7-3 7-3zM116 22l3 7 7 3-7 3-3 7-3-7-7-3 7-3z" fill="#d5b9ef"/>
      <circle cx="75" cy="88" r="4" fill="#f3a8ce"/><circle cx="57" cy="88" r="2.5" fill="#cbb4ec"/><circle cx="94" cy="88" r="2.5" fill="#cbb4ec"/>
    </svg><span>love &amp; stardust</span>
  </div>
</div>

<div class="sanrio-gif-gallery" aria-label="My Melody and Kuromi animated stickers">
  <div class="sanrio-gif-tile"><iframe src="https://tenor.com/embed/16074493694275332878" title="My Melody and Kuromi dancing" loading="lazy" allowtransparency="true"></iframe><span class="sanrio-gif-label">♡ sweet friends ♡</span></div>
  <div class="sanrio-gif-tile"><iframe src="https://tenor.com/embed/19353059" title="Sanrio My Melody and Kuromi" loading="lazy" allowtransparency="true"></iframe><span class="sanrio-gif-label">✦ best buddies ✦</span></div>
  <div class="sanrio-gif-tile"><iframe src="https://tenor.com/embed/19854851" title="My Melody and Kuromi with cake" loading="lazy" allowtransparency="true"></iframe><span class="sanrio-gif-label">♡ little treats ♡</span></div>
</div>

<div class="card">
<h1>OpenFlowFrames</h1>
<p class="sub">เพิ่มเฟรมให้คลิปให้ลื่นขึ้น · made with ♡</p>
{% if request.args.get('err') %}<div class="err">{{ request.args.get('err') }}</div>{% endif %}
{% if not logged %}
<form method="post" action="/login">
<input type="password" name="pw" placeholder="รหัสผ่าน" required>
<button class="btnp">เข้าสู่ระบบ</button>
</form>
{% else %}
<form method="post" action="/upload" enctype="multipart/form-data" id="f">
<label class="drop">
<input type="file" name="video" accept="video/mp4,video/quicktime" required id="v">
<div>แตะเพื่อเลือกคลิป (mp4 หรือ mov ไม่เกิน 100MB)</div>
<div class="fname" id="fn">ยังไม่ได้เลือกไฟล์</div>
</label>
<input type="hidden" name="duration" id="dur">
<div class="opts">
<label class="opt"><input type="radio" name="factor" value="2" checked><span>x2</span></label>
<label class="opt"><input type="radio" name="factor" value="4"><span>x4</span></label>
</div>
<button class="btnp" id="b">เริ่มประมวลผล</button>
</form>
<p class="terms">ห้ามอัปโหลดเนื้อหาที่ผิดกฎหมายหรือไม่เหมาะสม ผู้ดูแลมีสิทธิ์ลบไฟล์ได้ทุกเมื่อ<br>ไฟล์จะถูกลบอัตโนมัติหลัง 7 วัน</p>
<div class="nav">
{% if admin %}<a href="/admin">หน้าแอดมิน</a>{% else %}<span></span>{% endif %}
<a href="/logout">ออกจากระบบ</a>
</div>
{% endif %}
</div>
<div class="page-foot">made with <span>♡</span> in a little Sanrio-inspired world</div>
{% if logged %}
<div class="box">
<div class="qhead"><b>คิวงาน</b><span class="wk off" id="wk">กำลังเช็ก</span></div>
<ul id="ql"></ul>
</div>
{% endif %}
</div>
<script>{{ common|safe }}</script>
<script>
const v=document.getElementById('v');
if(v){
v.addEventListener('change',function(){
  const f=v.files[0];
  document.getElementById('fn').textContent=f?f.name:'ยังไม่ได้เลือกไฟล์';
  document.getElementById('dur').value='';
  if(!f) return;
  const u=URL.createObjectURL(f);
  const t=document.createElement('video');
  t.preload='metadata';
  t.onloadedmetadata=function(){document.getElementById('dur').value=isFinite(t.duration)?t.duration.toFixed(2):'';URL.revokeObjectURL(u);};
  t.onerror=function(){URL.revokeObjectURL(u);};
  t.src=u;
});
document.getElementById('f').addEventListener('submit',function(){const b=document.getElementById('b');b.disabled=true;b.textContent='กำลังอัปโหลด...';});
}
async function loadQueue(){
  const box=document.getElementById('ql');
  if(!box) return;
  try{
    const r=await fetch('/queue',{cache:'no-store'});
    if(!r.ok) return;
    const q=await r.json();
    setWorker(q.worker);
    renderQueue(box,q,{after:loadQueue});
  }catch(e){}
}
loadQueue();
setInterval(loadQueue,5000);
</script>
</body></html>
"""


JOB_PAGE = """
<!doctype html><html lang="th"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>สถานะงาน</title>
<link href="https://fonts.googleapis.com/css2?family=Mitr:wght@400;600&display=swap" rel="stylesheet">
<style>{{ base|safe }}
body{display:flex;align-items:center;justify-content:center;overflow-x:hidden}
.blob{position:fixed;border-radius:50%;filter:blur(40px);opacity:.5;pointer-events:none}
.b1{width:260px;height:260px;background:#ffc2e2;top:-60px;left:-80px}
.b2{width:220px;height:220px;background:#d8c2ff;bottom:-60px;right:-60px}
.stage{position:relative;z-index:1;display:flex;align-items:center;justify-content:center;width:100%;max-width:860px}
.main{width:100%;max-width:420px;flex-shrink:0;text-align:center;background:rgba(255,255,255,.9)}
h2{margin:6px 0 2px;font-size:22px;color:#d6539a}
.sub{color:#a583a5;font-size:14px;margin:0 0 18px;min-height:20px}
.bad{color:#c2185b}
.ring{width:150px;height:150px;margin:6px auto 4px;border-radius:50%;background:conic-gradient(#ffb3d9 calc(var(--p)*1%),#fde7f3 0);display:flex;align-items:center;justify-content:center;transition:background .4s}
.ring span{width:118px;height:118px;border-radius:50%;background:#fff;display:flex;align-items:center;justify-content:center;font-size:24px;font-weight:600;color:#c46aa6}
.pvbtn{width:100%;padding:14px;margin-top:16px;border:2px solid #e9d5ff;border-radius:999px;background:#fff;color:#9b6bb8;font-size:16px;font-weight:600;font-family:inherit}
.pvbtn:disabled{opacity:.45;cursor:not-allowed}
a.back{display:block;margin-top:16px;color:#b07aa8;font-size:14px;text-decoration:none}
.panel{background:#fff9fc;border-radius:28px;border:2px solid #fff;box-shadow:0 20px 50px rgba(200,140,190,.25);overflow:hidden;display:flex;flex-direction:column}
.phead{display:flex;align-items:center;justify-content:space-between;padding:14px 18px;border-bottom:1px solid #fde7f3}
.phead b{color:#d6539a;font-size:16px;font-weight:600}
.phead button{width:auto;background:#fde7f3;color:#c46aa6;border-radius:999px;padding:6px 14px;font-family:inherit}
.pbody{flex:1;display:flex;align-items:center;justify-content:center;background:#fde7f3;min-height:200px;padding:12px}
.pbody img,.pbody video{max-width:100%;max-height:70vh;border-radius:16px;display:none;background:#000}
.pnote{font-size:12px;color:#b59ab5;margin:0;padding:10px 16px;text-align:center}
@media (min-width:900px){
  .panel{width:0;opacity:0;margin-left:0;transition:width .45s cubic-bezier(.2,.8,.2,1),opacity .3s,margin .45s;min-width:0}
  .stage.open .panel{width:440px;opacity:1;margin-left:24px}
  .panel .pbody{min-width:400px}
}
@media (max-width:899px){
  .panel{position:fixed;left:0;right:0;bottom:0;top:auto;height:82vh;border-radius:28px 28px 0 0;z-index:10;transform:translateY(105%);transition:transform .45s cubic-bezier(.2,.8,.2,1)}
  .stage.open .panel{transform:translateY(0)}
}
</style></head><body>
<div class="blob b1"></div><div class="blob b2"></div>
<div class="sanrio-sparkles"></div><div class="sanrio-float f1">✿</div><div class="sanrio-float f2">♡</div><div class="sanrio-float f3">✦</div>
<div class="stage" id="stage">
  <div class="card main">
    
<div class="static-art-strip" aria-label="Decorative pastel illustrations">
  <div class="static-art-card">
    <svg viewBox="0 0 150 112" role="img" aria-label="Pastel bunny illustration">
      <ellipse cx="75" cy="94" rx="39" ry="7" fill="#e9d9f0"/>
      <path d="M52 45C37 8 43 2 56 12c10 8 13 20 15 31M91 43c4-36 18-43 22-28 3 12-5 25-13 34" fill="#ffd7e8" stroke="#d99abf" stroke-width="2.5" stroke-linecap="round"/>
      <path d="M54 43c-5-22-4-30 2-26 6 4 9 16 10 27M96 43c4-23 11-30 13-21 2 8-4 17-9 24" fill="#fff4f8"/>
      <circle cx="75" cy="62" r="31" fill="#fff8fb" stroke="#e8b5d1" stroke-width="2.5"/>
      <circle cx="64" cy="61" r="2.8" fill="#70566e"/><circle cx="86" cy="61" r="2.8" fill="#70566e"/>
      <ellipse cx="55" cy="70" rx="6" ry="3.5" fill="#f5b4d0"/><ellipse cx="95" cy="70" rx="6" ry="3.5" fill="#f5b4d0"/>
      <path d="M72 70q3 4 6 0" fill="none" stroke="#a9789d" stroke-width="2" stroke-linecap="round"/>
      <path d="M97 39q12-13 22-2q-3 14-17 13q-9-2-5-11" fill="#ef9dc7" stroke="#d783b1" stroke-width="1.5"/>
      <circle cx="109" cy="42" r="3" fill="#fff2fa"/>
      <path d="M28 32l3 6 6 3-6 3-3 6-3-6-6-3 6-3z" fill="#e8b9f2"/>
    </svg><span>sweet bunny</span>
  </div>
  <div class="static-art-card">
    <svg viewBox="0 0 150 112" role="img" aria-label="Lavender jester kitten illustration">
      <ellipse cx="75" cy="94" rx="39" ry="7" fill="#e4d9f3"/>
      <path d="M49 45Q26 20 39 10q15-7 27 22Q82 4 101 12q15 8-1 34" fill="#51445f" stroke="#392f48" stroke-width="2.5"/>
      <path d="M39 12q-3-10 7-8q8 2 12 17M101 14q8-13 14-5q4 8-7 18" fill="#d8c2f4" stroke="#51445f" stroke-width="2"/>
      <circle cx="75" cy="63" r="31" fill="#f8f4ff" stroke="#b8a2d7" stroke-width="2.5"/>
      <path d="M57 61q7-9 14 0M80 61q7-9 14 0" fill="none" stroke="#55465e" stroke-width="2.5" stroke-linecap="round"/>
      <ellipse cx="55" cy="71" rx="6" ry="3.5" fill="#e8b8dc"/><ellipse cx="95" cy="71" rx="6" ry="3.5" fill="#e8b8dc"/>
      <path d="M72 73q3 3 6 0" fill="none" stroke="#80658f" stroke-width="2" stroke-linecap="round"/>
      <path d="M72 29l4-8 4 8-4 5z" fill="#ffb9dc" stroke="#fff" stroke-width="1"/>
      <path d="M109 39l3 6 6 3-6 3-3 6-3-6-6-3 6-3z" fill="#d5c0f3"/>
    </svg><span>midnight cutie</span>
  </div>
  <div class="static-art-card">
    <svg viewBox="0 0 150 112" role="img" aria-label="Pastel candy and stars illustration">
      <path d="M75 28c-18-17-39 5-21 22l21 22 21-22c18-17-3-39-21-22" fill="#ffc7e2" stroke="#e69dc6" stroke-width="2"/>
      <path d="M75 39c-10-10-22 2-12 12l12 12 12-12c10-10-2-22-12-12" fill="#fff5fb"/>
      <path d="M30 68l8-13 8 13-8 13z" fill="#d8c6fa" stroke="#b6a0e0" stroke-width="2"/>
      <path d="M112 69l7-12 7 12-7 12z" fill="#ffe2a9" stroke="#e6c27f" stroke-width="2"/>
      <path d="M31 27l3 7 7 3-7 3-3 7-3-7-7-3 7-3zM116 22l3 7 7 3-7 3-3 7-3-7-7-3 7-3z" fill="#d5b9ef"/>
      <circle cx="75" cy="88" r="4" fill="#f3a8ce"/><circle cx="57" cy="88" r="2.5" fill="#cbb4ec"/><circle cx="94" cy="88" r="2.5" fill="#cbb4ec"/>
    </svg><span>love &amp; stardust</span>
  </div>
</div>

    <div class="sanrio-gif-gallery compact"><div class="sanrio-gif-tile"><iframe src="https://tenor.com/embed/19353059" title="My Melody and Kuromi" loading="lazy" allowtransparency="true"></iframe></div><div class="sanrio-gif-tile"><iframe src="https://tenor.com/embed/23339145" title="Kuromi animated sticker" loading="lazy" allowtransparency="true"></iframe></div><div class="sanrio-gif-tile"><iframe src="https://tenor.com/embed/16074493694275332878" title="My Melody and Kuromi dancing" loading="lazy" allowtransparency="true"></iframe></div></div>
    <h2 id="st">กำลังตรวจสอบ</h2>
    <p class="sub" id="msg"></p>
    <div class="ring" id="ring" style="--p:0"><span id="pct">0%</span></div>
    <button class="pvbtn" id="openPv" disabled>ดูตัวอย่าง</button>
    <a class="btnp" id="dl" href="#" style="display:none">ดูหน้าดาวน์โหลด ♡</a>
    <div class="box" style="margin-top:18px;padding:14px">
      <div class="qhead"><b>คิวงาน</b><span class="wk off" id="wk">กำลังเช็ก</span></div>
      <ul id="ql"></ul>
    </div>
    <a class="back" href="/">กลับหน้าแรก</a>
  </div>
  <aside class="panel" id="panel">
    <div class="phead"><b>ตัวอย่าง</b><button id="closePv">ปิด</button></div>
    <div class="pbody">
      <img id="pvimg" alt="" onerror="document.getElementById('pnote').textContent='ยังไม่มีภาพตัวอย่าง รอสักครู่'">
      <video id="pv" controls playsinline preload="metadata"></video>
    </div>
    <p class="pnote" id="pnote">ภาพจะอัปเดตระหว่างทำงาน</p>
  </aside>
</div>
<script>{{ common|safe }}</script>
<script>
const jid="{{ jid }}";
const TITLE={pending:"อยู่ในคิวแล้ว",running:"กำลังทำให้ลื่นขึ้น",done:"เสร็จแล้ว",error:"ไม่สำเร็จ"};
const $=function(id){return document.getElementById(id);};
let state=null,lastImg=0,videoSet=false,myQ=null;
function setPct(p){$('ring').style.setProperty('--p',p);$('pct').textContent=p+'%';}
function openPanel(){$('stage').classList.add('open');refreshPreview(true);}
function closePanel(){$('stage').classList.remove('open');}
$('openPv').onclick=openPanel;
$('closePv').onclick=closePanel;
function refreshPreview(force){
  if(!$('stage').classList.contains('open')||!state) return;
  if(state.status==='done'){
    $('pvimg').style.display='none';
    const v=$('pv');
    if(!videoSet){v.src='/stream/'+jid;videoSet=true;}
    v.style.display='block';
    $('pnote').textContent='คลิปผลลัพธ์';
    return;
  }
  $('pv').style.display='none';
  if(state.has_preview&&(force||Date.now()-lastImg>4000)){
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
  let m=j.msg;
  if(j.status==='pending'){
    if(myQ){
      m=myQ.pos===1?'คิวถัดไป เครื่องจะเริ่มทันทีที่ว่าง':'ก่อนหน้าคุณอีก '+(myQ.pos-1)+' งาน · เสร็จประมาณ '+fmtSec(myQ.eta_sec);
    }else{
      m='คลิปของคุณอยู่ในคิวแล้ว';
    }
  }
  if(j.status==='running'&&myQ){m=j.msg+' · เหลือประมาณ '+fmtSec(myQ.eta_sec);}
  $('msg').textContent=m;
  $('msg').className=j.status==='error'?'sub bad':'sub';
  setPct(j.pct||0);
  $('openPv').disabled=!(j.has_preview||j.status==='done');
  $('openPv').textContent=j.status==='done'?'ดูคลิปผลลัพธ์':'ดูตัวอย่าง';
  refreshPreview(false);
  if(j.status==='done'){
    setPct(100);
    $('dl').href='/result/'+jid;$('dl').style.display='block';
    return;
  }
  if(j.status==='error') return;
  setTimeout(poll,3000);
}
async function loadQueue(){
  try{
    const r=await fetch('/queue',{cache:'no-store'});
    if(!r.ok) return;
    const q=await r.json();
    setWorker(q.worker);
    renderQueue($('ql'),q,{after:function(){location.href='/';}});
    const idx=q.items.findIndex(function(x){return x.id===jid;});
    myQ=idx>=0?{pos:idx+1,eta_sec:q.items[idx].eta_sec}:null;
  }catch(e){}
}
poll();
loadQueue();
setInterval(loadQueue,4000);
</script></body></html>
"""


ADMIN_PAGE = """
<!doctype html><html lang="th"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>แอดมิน</title>
<link href="https://fonts.googleapis.com/css2?family=Mitr:wght@400;600&display=swap" rel="stylesheet">
<style>{{ base|safe }}
body{padding:20px}
.wrap{max-width:900px;margin:0 auto}
.top{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:14px;flex-wrap:wrap}
.top b{color:#d6539a;font-size:22px}
.top a{color:#b07aa8;text-decoration:none;margin-left:12px;font-size:14px}
.row{background:#fff9fc;border-radius:22px;padding:16px 18px;margin-bottom:12px;border:2px solid #ffd6e8;display:flex;flex-wrap:wrap;gap:10px 16px;align-items:center}
.info{flex:1;min-width:220px}
.rn{font-weight:600;color:#6b4a6b;word-break:break-all}
.rm{font-size:12px;color:#b59ab5;margin-top:3px}
.acts{display:flex;gap:8px;flex-wrap:wrap}
.acts button,.acts a{width:auto;border:0;border-radius:999px;padding:8px 14px;font-size:13px;font-family:inherit;text-decoration:none;color:#fff;background:linear-gradient(135deg,#ff9ccc,#c9a6ff);cursor:pointer;display:inline-block}
.acts button.del{background:#ffe0ea;color:#c2185b}
.acts a.ghost{background:#e9f7f1;color:#2e8b6a}
.modal{position:fixed;inset:0;background:rgba(80,40,80,.35);display:none;align-items:center;justify-content:center;z-index:50;padding:16px}
.modal.show{display:flex}
.mcard{background:#fff9fc;border-radius:26px;padding:18px;width:100%;max-width:860px;max-height:92vh;overflow:auto}
.mhead{display:flex;justify-content:space-between;align-items:center;margin-bottom:12px}
.mhead b{color:#d6539a;font-size:18px}
.mhead button{width:auto;background:#fde7f3;color:#c46aa6;border-radius:999px;padding:6px 14px;font-family:inherit}
.pair{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.pair p{margin:0 0 6px;font-size:13px;color:#8b5fb5}
.pair video{width:100%;border-radius:16px;background:#000}
@media (max-width:640px){.pair{grid-template-columns:1fr}}
.note{color:#b59ab5;font-size:13px}
</style></head><body>
<div class="sanrio-sparkles"></div><div class="sanrio-orb pink"></div><div class="sanrio-orb purple"></div>
<div class="sanrio-float f1">✿</div><div class="sanrio-float f2">♡</div>
<div class="wrap sanrio-wrap">
  <div class="sanrio-banner"><div class="banner-copy"><div class="banner-kicker">♡ backstage control room ♡</div><div class="banner-title">Admin dashboard</div><div class="banner-desc">A sweet little place to manage your video queue.</div></div><div class="sanrio-sticker"><iframe src="https://tenor.com/embed/16074493694275332878" title="My Melody and Kuromi animated sticker" loading="lazy" allowtransparency="true"></iframe></div></div>
  
<div class="static-art-strip" aria-label="Decorative pastel illustrations">
  <div class="static-art-card">
    <svg viewBox="0 0 150 112" role="img" aria-label="Pastel bunny illustration">
      <ellipse cx="75" cy="94" rx="39" ry="7" fill="#e9d9f0"/>
      <path d="M52 45C37 8 43 2 56 12c10 8 13 20 15 31M91 43c4-36 18-43 22-28 3 12-5 25-13 34" fill="#ffd7e8" stroke="#d99abf" stroke-width="2.5" stroke-linecap="round"/>
      <path d="M54 43c-5-22-4-30 2-26 6 4 9 16 10 27M96 43c4-23 11-30 13-21 2 8-4 17-9 24" fill="#fff4f8"/>
      <circle cx="75" cy="62" r="31" fill="#fff8fb" stroke="#e8b5d1" stroke-width="2.5"/>
      <circle cx="64" cy="61" r="2.8" fill="#70566e"/><circle cx="86" cy="61" r="2.8" fill="#70566e"/>
      <ellipse cx="55" cy="70" rx="6" ry="3.5" fill="#f5b4d0"/><ellipse cx="95" cy="70" rx="6" ry="3.5" fill="#f5b4d0"/>
      <path d="M72 70q3 4 6 0" fill="none" stroke="#a9789d" stroke-width="2" stroke-linecap="round"/>
      <path d="M97 39q12-13 22-2q-3 14-17 13q-9-2-5-11" fill="#ef9dc7" stroke="#d783b1" stroke-width="1.5"/>
      <circle cx="109" cy="42" r="3" fill="#fff2fa"/>
      <path d="M28 32l3 6 6 3-6 3-3 6-3-6-6-3 6-3z" fill="#e8b9f2"/>
    </svg><span>sweet bunny</span>
  </div>
  <div class="static-art-card">
    <svg viewBox="0 0 150 112" role="img" aria-label="Lavender jester kitten illustration">
      <ellipse cx="75" cy="94" rx="39" ry="7" fill="#e4d9f3"/>
      <path d="M49 45Q26 20 39 10q15-7 27 22Q82 4 101 12q15 8-1 34" fill="#51445f" stroke="#392f48" stroke-width="2.5"/>
      <path d="M39 12q-3-10 7-8q8 2 12 17M101 14q8-13 14-5q4 8-7 18" fill="#d8c2f4" stroke="#51445f" stroke-width="2"/>
      <circle cx="75" cy="63" r="31" fill="#f8f4ff" stroke="#b8a2d7" stroke-width="2.5"/>
      <path d="M57 61q7-9 14 0M80 61q7-9 14 0" fill="none" stroke="#55465e" stroke-width="2.5" stroke-linecap="round"/>
      <ellipse cx="55" cy="71" rx="6" ry="3.5" fill="#e8b8dc"/><ellipse cx="95" cy="71" rx="6" ry="3.5" fill="#e8b8dc"/>
      <path d="M72 73q3 3 6 0" fill="none" stroke="#80658f" stroke-width="2" stroke-linecap="round"/>
      <path d="M72 29l4-8 4 8-4 5z" fill="#ffb9dc" stroke="#fff" stroke-width="1"/>
      <path d="M109 39l3 6 6 3-6 3-3 6-3-6-6-3 6-3z" fill="#d5c0f3"/>
    </svg><span>midnight cutie</span>
  </div>
  <div class="static-art-card">
    <svg viewBox="0 0 150 112" role="img" aria-label="Pastel candy and stars illustration">
      <path d="M75 28c-18-17-39 5-21 22l21 22 21-22c18-17-3-39-21-22" fill="#ffc7e2" stroke="#e69dc6" stroke-width="2"/>
      <path d="M75 39c-10-10-22 2-12 12l12 12 12-12c10-10-2-22-12-12" fill="#fff5fb"/>
      <path d="M30 68l8-13 8 13-8 13z" fill="#d8c6fa" stroke="#b6a0e0" stroke-width="2"/>
      <path d="M112 69l7-12 7 12-7 12z" fill="#ffe2a9" stroke="#e6c27f" stroke-width="2"/>
      <path d="M31 27l3 7 7 3-7 3-3 7-3-7-7-3 7-3zM116 22l3 7 7 3-7 3-3 7-3-7-7-3 7-3z" fill="#d5b9ef"/>
      <circle cx="75" cy="88" r="4" fill="#f3a8ce"/><circle cx="57" cy="88" r="2.5" fill="#cbb4ec"/><circle cx="94" cy="88" r="2.5" fill="#cbb4ec"/>
    </svg><span>love &amp; stardust</span>
  </div>
</div>

  <div class="top">
    <div><b>หน้าแอดมิน</b></div>
    <div><span class="wk off" id="wk">กำลังเช็ก</span><a href="/">หน้าแรก</a><a href="/logout">ออกจากระบบ</a></div>
  </div>
  <div id="list"></div>
<div class="page-foot">OpenFlowFrames · <span>♡</span> Sanrio-inspired interface</div>
</div>
<div class="modal" id="cmp">
  <div class="mcard">
    <div class="mhead"><b>เทียบก่อน-หลัง</b><button id="cmpClose">ปิด</button></div>
    <div class="pair">
      <div><p id="lb1"></p><video id="va" controls playsinline preload="metadata"></video></div>
      <div><p id="lb2"></p><video id="vb" controls playsinline preload="metadata"></video></div>
    </div>
  </div>
</div>
<script>{{ common|safe }}</script>
<script>
const $=function(id){return document.getElementById(id);};
const STATUS_TH={pending:"รอคิว",running:"กำลังทำ",done:"เสร็จแล้ว",error:"ไม่สำเร็จ"};
function el(tag,cls,text){const e=document.createElement(tag);if(cls)e.className=cls;if(text!=null)e.textContent=text;return e;}
function fmtTime(ts){return ts?new Date(ts*1000).toLocaleString('th-TH'):'-';}
function compare(j){
  $('lb1').textContent='ก่อน · '+(j.fps_in||'?')+' fps · '+(j.frames_in||'?')+' เฟรม';
  $('lb2').textContent='หลัง · '+(j.fps_out||'?')+' fps';
  $('va').src='/src/'+j.id;
  $('vb').src='/stream/'+j.id;
  $('cmp').classList.add('show');
}
function closeCmp(){
  $('cmp').classList.remove('show');
  $('va').pause();$('vb').pause();
  $('va').removeAttribute('src');$('vb').removeAttribute('src');
}
$('cmpClose').onclick=closeCmp;
$('cmp').onclick=function(e){if(e.target.id==='cmp')closeCmp();};
function render(items){
  const box=$('list');
  box.innerHTML='';
  if(!items.length){box.appendChild(el('p','note','ยังไม่มีงาน'));return;}
  items.forEach(function(j){
    const r=el('div','row');
    const info=el('div','info');
    info.appendChild(el('div','rn',j.name));
    info.appendChild(el('div','rm','ผู้อัปโหลด: '+(j.owner||'-')+' · '+(STATUS_TH[j.status]||j.status)));
    let line='ยาว '+(j.duration?Math.round(j.duration)+' วินาที':'-');
    if(j.fps_in) line+=' · '+j.fps_in+' → '+(j.fps_out||'?')+' fps';
    if(j.frames_in) line+=' · '+j.frames_in+' เฟรม';
    line+=' · ใช้เวลา '+fmtSec(j.proc_sec);
    info.appendChild(el('div','rm',line));
    info.appendChild(el('div','rm',fmtTime(j.created)));
    r.appendChild(info);
    const acts=el('div','acts');
    if(j.status==='done'){
      const c=el('button','',"เทียบก่อน-หลัง");
      c.onclick=function(){compare(j);};
      acts.appendChild(c);
      const d=el('a','ghost','โหลด');
      d.href='/download/'+j.id;
      acts.appendChild(d);
    }
    if(j.status!=='running'){
      const b=el('button','del','ลบ');
      b.onclick=function(){cancelJob(j.id,load);};
      acts.appendChild(b);
    }
    r.appendChild(acts);
    box.appendChild(r);
  });
}
async function load(){
  try{
    const w=await fetch('/worker',{cache:'no-store'});
    if(w.ok){setWorker(await w.json());}
    const r=await fetch('/jobs',{cache:'no-store'});
    if(!r.ok) return;
    const data=await r.json();
    render(data.items);
  }catch(e){}
}
load();
setInterval(load,8000);
</script></body></html>
"""



RESULT_PAGE = """
<!doctype html><html lang="th"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ดาวน์โหลดวิดีโอ · OpenFlowFrames</title>
<link href="https://fonts.googleapis.com/css2?family=Mitr:wght@400;600&display=swap" rel="stylesheet">
<style>{{ base|safe }}
body{min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px 16px}
.result-card{width:100%;padding:28px 24px}
.result-card h1{font-size:25px;color:#c46aa6;margin:0 0 6px}
.result-card .sub{margin-bottom:12px}
.result-art .halo{position:absolute}
.result-art iframe{z-index:2}
.file-name{background:#fff1f8;border:1px solid #f7d5e8;border-radius:18px;padding:13px;color:#916d96;font-size:13px;overflow-wrap:anywhere}
@media(max-width:560px){.result-card{padding:24px 18px}}
</style></head><body>
<div class="sanrio-sparkles"></div><div class="sanrio-orb pink"></div><div class="sanrio-orb purple"></div>
<div class="sanrio-float f1">✿</div><div class="sanrio-float f2">♡</div><div class="sanrio-float f3">✦</div>
<main class="card result-card sanrio-wrap">

<div class="static-art-strip" aria-label="Decorative pastel illustrations">
  <div class="static-art-card">
    <svg viewBox="0 0 150 112" role="img" aria-label="Pastel bunny illustration">
      <ellipse cx="75" cy="94" rx="39" ry="7" fill="#e9d9f0"/>
      <path d="M52 45C37 8 43 2 56 12c10 8 13 20 15 31M91 43c4-36 18-43 22-28 3 12-5 25-13 34" fill="#ffd7e8" stroke="#d99abf" stroke-width="2.5" stroke-linecap="round"/>
      <path d="M54 43c-5-22-4-30 2-26 6 4 9 16 10 27M96 43c4-23 11-30 13-21 2 8-4 17-9 24" fill="#fff4f8"/>
      <circle cx="75" cy="62" r="31" fill="#fff8fb" stroke="#e8b5d1" stroke-width="2.5"/>
      <circle cx="64" cy="61" r="2.8" fill="#70566e"/><circle cx="86" cy="61" r="2.8" fill="#70566e"/>
      <ellipse cx="55" cy="70" rx="6" ry="3.5" fill="#f5b4d0"/><ellipse cx="95" cy="70" rx="6" ry="3.5" fill="#f5b4d0"/>
      <path d="M72 70q3 4 6 0" fill="none" stroke="#a9789d" stroke-width="2" stroke-linecap="round"/>
      <path d="M97 39q12-13 22-2q-3 14-17 13q-9-2-5-11" fill="#ef9dc7" stroke="#d783b1" stroke-width="1.5"/>
      <circle cx="109" cy="42" r="3" fill="#fff2fa"/>
      <path d="M28 32l3 6 6 3-6 3-3 6-3-6-6-3 6-3z" fill="#e8b9f2"/>
    </svg><span>sweet bunny</span>
  </div>
  <div class="static-art-card">
    <svg viewBox="0 0 150 112" role="img" aria-label="Lavender jester kitten illustration">
      <ellipse cx="75" cy="94" rx="39" ry="7" fill="#e4d9f3"/>
      <path d="M49 45Q26 20 39 10q15-7 27 22Q82 4 101 12q15 8-1 34" fill="#51445f" stroke="#392f48" stroke-width="2.5"/>
      <path d="M39 12q-3-10 7-8q8 2 12 17M101 14q8-13 14-5q4 8-7 18" fill="#d8c2f4" stroke="#51445f" stroke-width="2"/>
      <circle cx="75" cy="63" r="31" fill="#f8f4ff" stroke="#b8a2d7" stroke-width="2.5"/>
      <path d="M57 61q7-9 14 0M80 61q7-9 14 0" fill="none" stroke="#55465e" stroke-width="2.5" stroke-linecap="round"/>
      <ellipse cx="55" cy="71" rx="6" ry="3.5" fill="#e8b8dc"/><ellipse cx="95" cy="71" rx="6" ry="3.5" fill="#e8b8dc"/>
      <path d="M72 73q3 3 6 0" fill="none" stroke="#80658f" stroke-width="2" stroke-linecap="round"/>
      <path d="M72 29l4-8 4 8-4 5z" fill="#ffb9dc" stroke="#fff" stroke-width="1"/>
      <path d="M109 39l3 6 6 3-6 3-3 6-3-6-6-3 6-3z" fill="#d5c0f3"/>
    </svg><span>midnight cutie</span>
  </div>
  <div class="static-art-card">
    <svg viewBox="0 0 150 112" role="img" aria-label="Pastel candy and stars illustration">
      <path d="M75 28c-18-17-39 5-21 22l21 22 21-22c18-17-3-39-21-22" fill="#ffc7e2" stroke="#e69dc6" stroke-width="2"/>
      <path d="M75 39c-10-10-22 2-12 12l12 12 12-12c10-10-2-22-12-12" fill="#fff5fb"/>
      <path d="M30 68l8-13 8 13-8 13z" fill="#d8c6fa" stroke="#b6a0e0" stroke-width="2"/>
      <path d="M112 69l7-12 7 12-7 12z" fill="#ffe2a9" stroke="#e6c27f" stroke-width="2"/>
      <path d="M31 27l3 7 7 3-7 3-3 7-3-7-7-3 7-3zM116 22l3 7 7 3-7 3-3 7-3-7-7-3 7-3z" fill="#d5b9ef"/>
      <circle cx="75" cy="88" r="4" fill="#f3a8ce"/><circle cx="57" cy="88" r="2.5" fill="#cbb4ec"/><circle cx="94" cy="88" r="2.5" fill="#cbb4ec"/>
    </svg><span>love &amp; stardust</span>
  </div>
</div>

<div class="banner-kicker">♡ a little video surprise ♡</div>
<div class="result-art"><div class="halo"></div><iframe src="https://tenor.com/embed/16074493694275332878" title="My Melody and Kuromi" loading="lazy" allowtransparency="true"></iframe></div>
<div class="sanrio-gif-gallery compact"><div class="sanrio-gif-tile"><iframe src="https://tenor.com/embed/19854851" title="My Melody and Kuromi" loading="lazy" allowtransparency="true"></iframe></div><div class="sanrio-gif-tile"><iframe src="https://tenor.com/embed/23339145" title="Kuromi" loading="lazy" allowtransparency="true"></iframe></div><div class="sanrio-gif-tile"><iframe src="https://tenor.com/embed/16074493694275332878" title="My Melody and Kuromi" loading="lazy" allowtransparency="true"></iframe></div></div>
<h1>วิดีโอของคุณพร้อมแล้ว!</h1>
<p class="sub">Your video is ready to download</p>
<div class="file-name">{{ filename }}</div>
<div class="result-meta"><span class="result-pill">✦ Completed</span><span class="result-pill">♡ OpenFlowFrames</span></div>
<div class="result-actions">
<a class="btnp" href="/download/{{ jid }}">ดาวน์โหลดวิดีโอ ♡</a>
<a class="btn-secondary" href="/job/{{ jid }}">กลับไปดูสถานะงาน</a>
<a class="btn-secondary" href="/">กลับหน้าแรก</a>
</div>
<p class="terms">ขอบคุณที่ใช้บริการนะ ขอให้สนุกกับวิดีโอของคุณ ♡</p>
</main></body></html>
"""


@app.route("/")
def index():
    return render_template_string(PAGE, logged=logged_in(), admin=is_admin(), base=BASE, common=COMMON)


@app.route("/login", methods=["POST"])
def login():
    name, admin = authenticate(request.form.get("pw", ""))
    if name is None:
        return redirect(url_for("index", err="รหัสผ่านไม่ถูกต้อง"))
    session["user"] = name
    session["admin"] = admin
    return redirect(url_for("index"))


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))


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
    try:
        duration = round(float(request.form.get("duration") or 0), 2) or None
    except ValueError:
        duration = None

    jid = uuid.uuid4().hex
    input_key = f"uploads/{jid}{ext}"
    s3.upload_fileobj(f.stream, BUCKET, input_key)
    put_job({
        "id": jid, "status": "pending", "msg": "รอคิว", "pct": 0, "has_preview": False,
        "factor": factor, "input": input_key, "created": time.time(),
        "orig_name": orig, "duration": duration, "owner": session.get("user"),
    })
    return redirect(url_for("job", jid=jid))


@app.route("/job/<jid>")
def job(jid):
    if not logged_in():
        abort(403)
    if get_job(jid) is None:
        abort(404)
    return render_template_string(JOB_PAGE, jid=jid, base=BASE, common=COMMON)


@app.route("/queue")
def queue():
    if not logged_in():
        abort(403)
    all_jobs = list_jobs()
    rates, allr = make_rates(all_jobs)
    live = [j for j in all_jobs if j.get("status") in ("pending", "running")]
    live.sort(key=lambda j: (j.get("status") != "running", j.get("created", 0)))
    t = 0.0
    items = []
    for j in live:
        total = est_seconds(j, rates, allr)
        remaining = total * (1 - j.get("pct", 0) / 100) if j["status"] == "running" else total
        t += remaining
        mine = j.get("owner") == session.get("user")
        items.append({
            "id": j["id"], "name": j.get("orig_name", "video"), "status": j["status"],
            "duration": j.get("duration"), "pct": j.get("pct", 0), "mine": mine,
            "can_delete": (mine or is_admin()) and j["status"] == "pending",
            "eta_sec": round(t),
        })
    return jsonify(worker=worker_status(), items=items)


@app.route("/worker")
def worker():
    if not logged_in():
        abort(403)
    return jsonify(worker_status())


@app.route("/jobs")
def jobs_api():
    if not is_admin():
        abort(403)
    rows = sorted(list_jobs(), key=lambda j: -j.get("created", 0))
    return jsonify(items=[{
        "id": j["id"], "name": j.get("orig_name", "video"), "owner": j.get("owner"),
        "status": j.get("status"), "pct": j.get("pct", 0), "duration": j.get("duration"),
        "factor": j.get("factor"), "fps_in": j.get("fps_in"), "fps_out": j.get("fps_out"),
        "frames_in": j.get("frames_in"), "proc_sec": j.get("proc_sec"), "created": j.get("created"),
    } for j in rows])


@app.route("/admin")
def admin():
    if not is_admin():
        abort(403)
    return render_template_string(ADMIN_PAGE, base=BASE, common=COMMON)


@app.route("/cancel/<jid>", methods=["POST"])
def cancel(jid):
    if not logged_in():
        abort(403)
    j = get_job(jid)
    if j is None:
        abort(404)
    if not (is_admin() or j.get("owner") == session.get("user")):
        return jsonify(ok=False, msg="ลบได้เฉพาะงานของคุณ"), 403
    if j.get("status") == "running":
        return jsonify(ok=False, msg="กำลังประมวลผลอยู่ ลบไม่ได้"), 409
    s3.delete_objects(Bucket=BUCKET, Delete={"Quiet": True, "Objects": [
        {"Key": f"jobs/{jid}.json"}, {"Key": j["input"]},
        {"Key": f"outputs/{jid}.mp4"}, {"Key": f"previews/{jid}.jpg"},
    ]})
    return jsonify(ok=True, msg="ลบแล้ว")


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
                "ResponseContentType": "video/mp4", "ResponseContentDisposition": "inline"},
        ExpiresIn=3600,
    )
    return redirect(url)


@app.route("/src/<jid>")
def src(jid):
    if not logged_in():
        abort(403)
    j = get_job(jid)
    if j is None:
        abort(404)
    if not (is_admin() or j.get("owner") == session.get("user")):
        abort(403)
    url = s3.generate_presigned_url(
        "get_object",
        Params={"Bucket": BUCKET, "Key": j["input"],
                "ResponseContentType": "video/mp4", "ResponseContentDisposition": "inline"},
        ExpiresIn=3600,
    )
    return redirect(url)


@app.route("/result/<jid>")
def result(jid):
    if not logged_in():
        abort(403)
    j = get_job(jid)
    if j is None:
        abort(404)
    if j.get("status") != "done":
        return redirect(url_for("job", jid=jid))
    return render_template_string(
        RESULT_PAGE, base=BASE, jid=jid,
        filename=output_name(j.get("orig_name", ""))
    )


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
