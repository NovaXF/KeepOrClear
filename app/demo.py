"""Generate clearly synthetic UI fixtures, never training data."""
from pathlib import Path
from PIL import Image,ImageDraw
from album import inventory,read_manifest,save_manifest,LABELS

def create_demo():
    base=Path(__file__).parent/'private/demo'
    folder=base/'images';folder.mkdir(parents=True,exist_ok=True)
    manifest=base/'manifest.csv'
    if manifest.exists():return manifest
    for i in range(14):
        width,height=(420,1800) if i%4==0 else (640,420)
        im=Image.new('RGB',(width,height),['#dbeafe','#dcfce7','#fef3c7','#fce7f3'][i%4]);d=ImageDraw.Draw(im)
        d.text((25,20),f'SYNTHETIC UI DEMO {i+1}\nNOT REAL TRAINING DATA',fill='#243047',font_size=22)
        for y in range(100,height-30,75):
            d.rounded_rectangle((25,y,width-25,y+45),radius=10,fill='white')
            d.text((40,y+10),f'Example block {y//75}',fill='#374151',font_size=18)
        im.save(folder/f'demo_{i:02}.png')
    (folder/'duplicate.png').write_bytes((folder/'demo_00.png').read_bytes())
    (folder/'unreadable.jpg').write_bytes(b'synthetic broken file')
    inventory(folder,manifest)
    rows=read_manifest(manifest)
    for i,row in enumerate(rows):
        if not row['error']:row['label']=LABELS[i%len(LABELS)];row['tags']='合成界面演示，不用于训练'
    save_manifest(manifest,rows)
    return manifest

if __name__=='__main__':print(create_demo())
