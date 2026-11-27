"""Prepare pinned local weights distributed with RapidOCR; never called by a request."""
from pathlib import Path
import hashlib,importlib.metadata,json,shutil
import rapidocr
from dynamic_backend.ocr_engine import MODEL_DIR

def main():
    source=Path(rapidocr.__file__).parent/'models';MODEL_DIR.mkdir(parents=True,exist_ok=True)
    names={'Det':'PP-OCRv6_det_small.onnx','Cls':'ch_ppocr_mobile_v2.0_cls_mobile.onnx','Rec':'PP-OCRv6_rec_small.onnx'}
    manifest=dict(model_version='RapidOCR-'+importlib.metadata.version('rapidocr')+'-PP-OCRv6-small-cpu',inference_location='local_backend_cpu',models={})
    for section,name in names.items():
        path=source/name
        if not path.is_file():raise RuntimeError('Packaged OCR weight missing: '+name)
        dest=MODEL_DIR/name;shutil.copyfile(path,dest)
        manifest['models'][section]=dict(file=name,sha256=hashlib.sha256(dest.read_bytes()).hexdigest(),bytes=dest.stat().st_size)
    (MODEL_DIR/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print('Prepared packaged local OCR weights and SHA256 manifest. No screenshot was transmitted.')

if __name__=='__main__':main()
