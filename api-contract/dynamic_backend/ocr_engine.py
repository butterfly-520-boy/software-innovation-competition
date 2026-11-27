"""CPU-only OCR with explicit local model paths and bounded raster input."""
from io import BytesIO
from pathlib import Path
import hashlib,json,math,threading
from .config import ROOT

MODEL_DIR=ROOT/'api-contract/var/ocr-models'


def prepare_windows_runtime():
    import os
    if os.name!='nt':return
    import ctypes
    system=Path(os.environ.get('SystemRoot','C:/Windows'))/'System32'
    for name in ('vcruntime140.dll','vcruntime140_1.dll','msvcp140.dll','concrt140.dll'):
        path=system/name
        if path.is_file():ctypes.WinDLL(str(path),winmode=0x1100)


def canonical_image(raw):
    from PIL import Image,ImageOps,UnidentifiedImageError
    from .repository import BackendError
    try:
        with Image.open(BytesIO(raw)) as opened:
            if opened.format not in ('PNG','JPEG','WEBP') or opened.width*opened.height>20_000_000 or max(opened.size)>12000:
                raise ValueError('Raster limit')
            image=ImageOps.exif_transpose(opened).convert('RGB')
            image.thumbnail((2400,2400))
            if min(image.size)<16:raise ValueError('Image too small')
            out=BytesIO();image.save(out,format='PNG');return image,out.getvalue()
    except (UnidentifiedImageError,ValueError,OSError,Image.DecompressionBombError) as exc:
        raise BackendError(422,'INVALID_OCR_IMAGE','图片无法识别、尺寸过小或超过像素限制；请使用正常的PNG/JPEG/WebP截图。') from exc


class LocalOCR:
    def __init__(self,model_dir=MODEL_DIR):self.model_dir=Path(model_dir);self._engine=None;self.lock=threading.Lock()
    def available(self):
        try:
            import importlib.util
            if any(importlib.util.find_spec(name) is None for name in ('rapidocr','onnxruntime','PIL')):return False
            m=json.loads((self.model_dir/'manifest.json').read_text(encoding='utf-8'))
            return all((self.model_dir/r['file']).is_file() for r in m['models'].values())
        except (OSError,ValueError,KeyError):return False
    def _load(self):
        from .repository import BackendError
        if self._engine is not None:return
        if not self.available():raise BackendError(503,'OCR_MODELS_NOT_READY','本地OCR模型尚未准备好，请先运行setup_ocr_models.py。')
        prepare_windows_runtime()
        from rapidocr import RapidOCR
        manifest=json.loads((self.model_dir/'manifest.json').read_text(encoding='utf-8'))
        params={'Global.log_level':'warning','Global.max_side_len':2400,'Global.text_score':.35,
                'EngineConfig.onnxruntime.intra_op_num_threads':1,'EngineConfig.onnxruntime.inter_op_num_threads':1}
        for section,row in manifest['models'].items():
            path=(self.model_dir/row['file']).resolve()
            if not path.is_relative_to(self.model_dir.resolve()) or hashlib.sha256(path.read_bytes()).hexdigest()!=row['sha256']:
                raise BackendError(503,'OCR_MODEL_CHECKSUM','本地OCR模型校验失败，请重新准备模型。')
            params[section+'.model_path']=str(path)
        self._engine=RapidOCR(params=params);self.model_version=manifest['model_version']
    def recognize(self,image):
        prepare_windows_runtime()
        import numpy as np
        with self.lock:
            self._load();result=self._engine(np.asarray(image),text_score=.35)
            lines=[];width,height=image.size
            if result.txts is not None:
                for text,confidence,box in zip(result.txts,result.scores,result.boxes):
                    if not text.strip() or not math.isfinite(float(confidence)):continue
                    left=max(0.,min(float(p[0]) for p in box)/width);right=min(1.,max(float(p[0]) for p in box)/width)
                    top=max(0.,min(float(p[1]) for p in box)/height);bottom=min(1.,max(float(p[1]) for p in box)/height)
                    if left>=right or top>=bottom:continue
                    lines.append(dict(line_id='line_pending',text=text.strip()[:1000],confidence=max(0.,min(1.,float(confidence))),bbox=[left,top,right,bottom]))
            lines.sort(key=lambda l:(round(l['bbox'][1],3),l['bbox'][0]))
            for i,line in enumerate(lines):line['line_id']='line_'+str(i+1)
            return lines[:500],self.model_version
