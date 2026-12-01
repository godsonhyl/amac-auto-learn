"""滑块验证码缺口定位：梯度模板匹配 + 服务端校验反馈"""
import base64, io, re
import numpy as np
from PIL import Image

def decode_img(b64):
    if "," in b64:
        b64 = b64.split(",", 1)[1]
    return Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")

def find_piece(img):
    """定位底部白条里的拼图块（左侧非白区域）"""
    a = np.array(img); H,W,_ = a.shape
    strip = a[200:H]
    nonwhite = (strip < 240).any(axis=2)
    cols = np.where(nonwhite.any(axis=0))[0]
    if len(cols)==0: return None
    x0, x1 = cols.min(), cols.max()+1
    rows = np.where(nonwhite[:, x0:x1].any(axis=1))[0]
    y0, y1 = rows.min(), rows.max()+1
    return (x0, 200+y0, x1, 200+y1)

def grad(a):
    g = np.array(Image.fromarray(a.astype(np.uint8)).convert("L"), dtype=float)
    gx = np.zeros_like(g); gy = np.zeros_like(g)
    gx[:,1:-1] = g[:,2:] - g[:,:-2]
    gy[1:-1,:] = g[2:,:] - g[:-2,:]
    return np.sqrt(gx*gx + gy*gy)

def norm(x):
    x = x - x.mean()
    n = np.linalg.norm(x)
    return x/n if n>1e-6 else x

def locate_gap(img, y_hint, top_k=6):
    """在照片区域(0..200)滑窗匹配拼图块的梯度结构，返回候选 x 列表"""
    a = np.array(img)
    piece = find_piece(img)
    if piece is None: return []
    px0,py0,px1,py1 = piece
    ph, pw = py1-py0, px1-px0
    # 拼图块缩放到约 40x40 便于搜索
    target_h = 40
    scale = target_h/ph
    tw = max(8,int(round(pw*scale)))
    pil_piece = Image.fromarray(a[py0:py1, px0:px1]).resize((tw,target_h), Image.LANCZOS)
    tgrad = grad(np.array(pil_piece))
    tflat = norm(tgrad.flatten())
    photo = a[:200]
    ph_grad = grad(photo)
    H,W = photo.shape[:2]
    # 缺口纵坐标 y_hint -> 搜索窗口中心
    yc = int(y_hint)
    cands = []
    for y in range(max(0,yc-target_h//2-6), min(H-target_h, yc+target_h//2+6)):
        for x in range(0, W-tw):
            patch = ph_grad[y:y+target_h, x:x+tw]
            score = float((norm(patch.flatten())*tflat).sum())
            cands.append((score, x, y))
    cands.sort(reverse=True)
    # 同一 x 只保留最高分
    seen=set(); out=[]
    for sc,x,y in cands:
        if x in seen: continue
        seen.add(x); out.append((sc,x,y))
        if len(out)>=top_k: break
    return out, (px0,py0,px1,py1)

if __name__ == "__main__":
    # 离线标定脚本：抓 6 张验证码，用服务端校验反馈统计命中率。
    # requests 只是这里的调试依赖，主流程不需要（故不在 requirements.txt 里）。
    try:
        import requests
    except ImportError:
        raise SystemExit("离线标定需要 requests：pip install requests")
    import json
    s = requests.Session()
    s.headers.update({"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
                      "Referer":"https://peixun.amac.org.cn/login/index/index","X-Requested-With":"XMLHttpRequest"})
    ok=0; total=0
    for trial in range(6):
        d = s.get('https://peixun.amac.org.cn/captcha/captcha', timeout=30).json()["data"]
        img = decode_img(d["img"]); key=d["key"]; y=int(d["y"])
        cands, piece = locate_gap(img, y)
        if not cands:
            print("no piece found"); continue
        best = cands[0]
        # 服务端校验反馈
        r = s.post('https://peixun.amac.org.cn/captcha/check-captcha', timeout=30,
                   data={"sliderKey":key,"sliderX":best[1]})
        j = r.json()
        success = j.get("success")==1
        total+=1; ok += 1 if success else 0
        print(f"trial{trial}: piece={piece} y={y} top3={[(round(c[0],3),c[1]) for c in cands[:3]]} -> check success={success} msg={j.get('message')}")
        img.save(f"cap_t{trial}.png")
    print(f"\n命中率: {ok}/{total}")
