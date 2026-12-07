"""Rectify the two booth faces, reconstructing graphics hidden by attendees."""
from pathlib import Path
import sys
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

root=Path(sys.argv[1])
src=cv2.imread(str(root/'房间贴图.jpg'))
if src is None:
    raise FileNotFoundError(root/'房间贴图.jpg')
src=cv2.resize(src,(800,600))
out=root/'video_style'
out.mkdir(exist_ok=True)
for side,quad,width in [
    ('front',[(151,353),(393,320),(393,542),(148,494)],1200),
    ('side',[(393,320),(700,356),(707,487),(393,542)],1900)]:
    height=850
    corners=np.float32([(0,0),(width,0),(width,height),(0,height)])
    transform=cv2.getPerspectiveTransform(np.float32(quad),corners)
    ref=cv2.warpPerspective(src,transform,(width,height))
    # Sample unobstructed ink across the upper wall. Rebuild the occluded lower gradient.
    tone=np.median(ref[125:182],axis=0).astype('float32')
    tone=cv2.GaussianBlur(tone[None,:,:],(0,0),width*.065)[0]
    x=np.linspace(0,1,width)[None,:,None]
    y=np.linspace(0,1,height)[:,None,None]
    rose=np.median(src[515:528,340:353],axis=(0,1))
    weight=np.clip((y-.35)/.65,0,1)**1.4*(.80 if side=='front' else .54)
    rgb=(tone[None,:,:]*(1-weight)+rose*weight).clip(0,255).astype('uint8')
    canvas=Image.fromarray(rgb[:,:,::-1].copy())
    draw=ImageDraw.Draw(canvas,'RGBA')
    # Copy the actual printed marks from the unobscured top edge.
    for l,r in ([(.018,.13),(.80,.98)] if side=='front' else [(.037,.23),(.89,.985)]):
        box=(int(l*width),int(.025*height),int(r*width),int(.154*height))
        canvas.paste(Image.fromarray(ref[:,:,::-1]).crop(box),box[:2])
    font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',int(height*.046))
    for u in ([.10,.67] if side=='front' else [.12,.82]):
        cx,cy=int(u*width),int(.63*height)
        radius=int(height*.127)
        yy,xx=np.mgrid[-radius:radius+1,-radius:radius+1]/radius
        light=np.clip(.55-.45*xx-.45*yy,0,1)
        orb=np.uint8(np.stack([110+115*light,13+56*light,53-15*light],axis=-1))
        mask=Image.fromarray(np.uint8(np.hypot(xx,yy)<=1)*255)
        canvas.paste(Image.fromarray(orb),(cx-radius,cy-radius),mask)
        for sign in [-1,1]:
            px=cx+sign*radius*.38
            draw.line([(px-sign*7,cy-19),(px+sign*5,cy),(px-sign*7,cy+19)],fill=(246,229,237,245),width=9)
    for u in ([.57] if side=='front' else [.41,.73]):
        draw.multiline_text((int(width*u),int(height*.36)),'Hello,\nCreator',font=font,spacing=0,fill=(228,224,248,255))
    canvas.save(out/f'booth_{side}.png')
