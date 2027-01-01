from PIL import Image,ImageDraw,ImageFont,ImageFilter
import random
random.seed(33)
font='/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf'
f=ImageFont.truetype(font,15)
im=Image.new('RGBA',(1280,720))
d=ImageDraw.Draw(im)
def center(y,t,s,c):
 ft=ImageFont.truetype(font,s)
 d.text((640,y),t,c,font=ft,anchor='mm')
mask=Image.new('L',im.size)
p=ImageDraw.Draw(mask)
for sign in [-1,1]:
 def line(x,y):return (640+sign*x,y)
 def oval(x,y,a,b,v):
  X,Y=line(x,y);p.ellipse((X-a,Y-b,X+a,Y+b),v)
 def poly(coords,v):p.polygon([line(x,y) for x,y in coords],v)
 p.line([line(-212,178),line(212,486)],155,32)
 for y,k in [(178,-1),(486,1)]:
  oval(201,y+15*k,21,20,170);oval(227,y-9*k,21,20,170)
oval(0,247,168,154,0)
oval(0,250,155,144,255)
for sign in [-1,1]:
 poly([(0,318),(132,306),(141,364),(92,387),(85,444),(57,476),(0,484)],0)
 poly([(0,311),(120,296),(128,353),(78,375),(70,434),(47,461),(0,470)],245)
 poly([(17,296),(110,259),(117,298),(95,332),(48,335),(25,319)],0)
 poly([(0,325),(7,325),(25,364),(8,364),(0,355)],0)
 poly([(0,394),(75,384),(73,399),(0,407)],0)
 for x in (9,27,45,63):p.line([line(x,381-x//7),line(x,441-x//7)],0,9)
 poly([(44,108),(26,154),(46,150),(21,200),(36,161),(14,165),(35,106)],0)
for y in range(96,528,14):
 for x in range(361,924,9):
  v=mask.getpixel((x,y))
  if v:
   edge=min(mask.getpixel((x+i,y+j)) for i,j in [(9,0),(-9,0),(0,-14),(0,14)])==0
   t='@' if edge else random.choice('##%8X$+*' if v>180 else 'X+=#')
   d.text((x,y),t,(255 if edge else v,38 if edge else 10,46 if edge else 24),font=f,anchor='mm')
center(577,'darksecklabz',69,'#ff2234')
for a,b in [(252,358),(922,1028)]:
 d.line((a,577,b,577),'#ab0019',2)
center(642,'[   S Y S T E M   /   B O O T   ]',16,'#da1830')
glow=im.filter(ImageFilter.GaussianBlur(9))
art=Image.alpha_composite(glow,im)
def save(img,name):
 img.save('theme/'+name+'.png');img.transpose(Image.Transpose.ROTATE_270).save('theme/'+name+'R.png')
save(art,'mark')
drops=[]
for i in range(6):
 a=Image.new('RGBA',(16,270))
 for j in range(15):
  ImageDraw.Draw(a).text((8,9+18*j),random.choice('01:|/+#$%<>'),(240,9,24,int(185*((j+1)/15)**1.8)),font=f,anchor='mm')
 save(a,'rain'+str(i));drops.append(a)
frames=[]
for n in range(48):
 a=Image.new('RGBA',im.size,'black')
 for i in range(64):
  x=i*20+2;y=(i*397+i*i*13+n* (21 if i%3 else 42))%1008-270
  r=drops[i%6].copy()
  if 312<x<970:r.putalpha(r.getchannel('A').point(lambda x:x*.18))
  a.alpha_composite(r,(x,y))
 a.alpha_composite(art)
 if not n:a.convert('RGB').save('preview.png')
 frames.append(a.convert('RGB').resize((640,360)).quantize(64))
frames[0].save('preview.gif',save_all=True,append_images=frames[1:],duration=80,loop=0)
