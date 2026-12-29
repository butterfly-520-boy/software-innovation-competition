"""Screenshot candidates and user review. OCR is never a verified checkout quote."""
from decimal import Decimal,InvalidOperation
import re
from .identification import identify,key
from .price_data import condition,price_configuration,price_scope

VERSION='screenshot-review-1.2.0'
PRICE_KINDS={'listed':'图中标价','coupon':'图中券后价','member':'图中会员价','installment':'图中分期金额','deposit':'图中定金','unknown':'图中金额（性质未确认）'}
MONEY_PATTERN = re.compile(
    r'(?:(USD|CNY|RMB|JPY|EUR)\s*|([¥￥$€])\s*)'
    r'(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d{1,12}(?:\.\d{1,2})?)(?![\d.])',
    re.I,
)
PRICE_LABELS = (
    ('installment', r'分期|每期|月供|\d+\s*期'),
    ('deposit', r'定金|订金|预付'),
    ('member', r'会员|PLUS|专享'),
    ('coupon', r'券后|用券|补贴后|到手'),
    ('listed', r'标价|售价|价格|现价|原价|京东价'),
)


def nearby_price_labels(line, lines):
    left, top, right, bottom = line['bbox']
    height = bottom - top
    neighbours = []
    for other in lines:
        if other is line or MONEY_PATTERN.search(other['text'].replace('，', ',')):
            continue
        x1, y1, x2, y2 = other['bbox']
        overlap = min(bottom, y2) - max(top, y1)
        gap = max(left - x2, x1 - right, 0)
        if overlap >= min(height, y2 - y1) * .5 and gap <= min(.05, max(.012, height * 1.2)):
            neighbours.append((gap, other['text']))
    return [text for _, text in sorted(neighbours)[:2]]


def candidates_from_lines(lines):
    candidates=[]
    full='\n'.join(l['text'] for l in lines)
    chinese=bool(re.search('[\u4e00-\u9fff]',full))
    for line in lines:
        text=line['text'].replace('，',',')
        # Currency is required; bare quantities, capacities and coupon discounts
        # do not become money candidates merely because they contain digits.
        matches = list(MONEY_PATTERN.finditer(text))
        for index, match in enumerate(matches):
            code,symbol,amount=match.groups();code=(code or '').upper()
            currency={'RMB':'CNY'}.get(code,code) if code else 'USD' if symbol=='$' else 'EUR' if symbol=='€' else 'CNY' if chinese else None
            try:amount=format(Decimal(amount.replace(',','')),'f')
            except InvalidOperation:continue
            before = matches[index - 1].end() if index else 0
            # In a shared OCR line, the text between two amounts is the label for
            # the next amount. Do not let the second price change the first kind.
            after = match.end() if index + 1 < len(matches) else len(text)
            local_text = text[max(before, match.start()-24):min(after, match.end()+24)]
            neighbours = nearby_price_labels(line, lines) if len(matches) == 1 else []
            context = ' '.join([local_text, *neighbours])[:500]
            kind = next((kind for segment in [local_text, *neighbours] for kind, pattern in PRICE_LABELS
                         if re.search(pattern, segment, re.I)), 'unknown')
            candidates.append(dict(candidate_id='candidate_'+str(len(candidates)+1),line_id=line['line_id'],amount=amount,currency=currency,price_kind=kind,context=context,confidence=line['confidence']))
    identity=identify(full)
    model=''
    if identity.status=='identified':
        model = identity.model if identity.model.lower().startswith(identity.brand.lower()+' ') else identity.brand+' '+identity.model
    model_line=None
    if model:
        match=next((l for l in lines if key(identity.model) in key(l['text'])
                    or identify(l['text']).model_key==identity.model_key),None)
        model_line=match['line_id'] if match else None
        # Add nearby configuration text only when it does not introduce another model.
        if match:
            close=' '.join(l['text'] for l in lines if abs(l['bbox'][1]-match['bbox'][1])<.06)
            detail=identify(model+' '+close)
            if detail.status=='identified' and detail.model_key==identity.model_key:
                if detail.attributes.get('storage_gb'):
                    ram = detail.attributes.get('ram_gb')
                    model += ' ' + (ram + 'GB+' if ram else '') + detail.attributes['storage_gb']+'GB'
                elif detail.attributes.get('ram_gb'):
                    model += ' 运行内存' + detail.attributes['ram_gb'] + 'GB'
                if detail.attributes.get('sales_region')=='china':model+=' 国行'
    notices=['OCR结果需要核对后才参与分析；识别可信度不是报价真实性或型号关联概率。','截图拍摄时间和结算条件未核实，图中价格不代表当前到手价。']
    if any(l['confidence']<.85 for l in lines):notices.append('存在较低可信度文字，请对照框选区域核查。')
    if identity.status=='ambiguous':notices.append('截图中可能有多个商品型号，请明确本次使用的型号与金额。')
    if len(candidates)>1:notices.append('识别到多个金额，请区分商品价格、分期、定金和优惠说明。')
    return candidates[:50],model,model_line,notices


def apply_review(report,body,target_identity=None):
    from .common import BackendError
    if body['expected_ocr_revision']!=report['revision']:raise BackendError(412,'OCR_REVISION_CONFLICT','截图识别记录已更新，请重新打开核对页。')
    selected=next((l for l in report['lines'] if l['line_id']==body.get('price_line_id')),None)
    if body.get('price_line_id') and selected is None:raise BackendError(422,'OCR_LINE_NOT_FOUND','所选文字区域不属于这张截图。')
    model=identify(body['model_text'])
    if model.status=='ambiguous':raise BackendError(422,'AMBIGUOUS_SCREENSHOT_MODEL','请只保留本次商品的一个明确型号。')
    if 'ambiguous' in model.attributes.values():
        raise BackendError(422,'AMBIGUOUS_SCREENSHOT_MODEL','请只保留与图中金额对应的一种内存、容量、地区和套装。')
    decision='user_confirmed_model';reasons=[]
    if target_identity is not None:
        from .identification import match_identity
        if model.status=='identified' and target_identity.status=='identified':
            decision,reasons=match_identity(target_identity,model)
            if decision in ('rejected','ambiguous'):raise BackendError(422,'SCREENSHOT_PRODUCT_MISMATCH','截图核对值与所选商品不一致：'+'；'.join(reasons))
        else:decision='user_selected_unresolved';reasons=['型号尚未完整识别；关联来自用户明确选择，不是自动核实。']
    reviewed=dict(report);reviewed['review']=dict(body);reviewed['state']='reviewed';reviewed['revision']=report['revision']+1
    reviewed['association_review']=dict(decision=decision,reasons=reasons)
    return reviewed


def reviewed_source(report,asset):
    from .source_types import ParsedSource, Fact
    body=report['review'];model=identify(body['model_text']);bbox=[0.,0.,1.,1.]
    selected=next((l for l in report['lines'] if l['line_id']==body.get('price_line_id')),None)
    if selected:bbox=selected['bbox']
    parsed=ParsedSource('', 'user_screenshot','asset','parsed','截图内容已由用户核对；价格性质及拍摄时间仍按图中资料处理。',
        title=body['model_text'],brand=model.brand,category=model.category,external_id=asset['asset_id']+':'+str(report['revision']),identity_status='user_claimed')
    parsed.identity=model;parsed.asset_id=asset['asset_id'];parsed.ocr_revision=report['revision'];parsed.confirmed_target_id=body.get('target_product_id')
    parsed.ocr_model_version=report['model_version']
    parsed.sha256=asset['sha256'];parsed.storage_key=asset['storage_key'];parsed.collected_at=asset['created_at'].isoformat()+'+00:00'
    parsed.asset_locator=dict(kind='image',page=1,bbox=bbox)
    model_line=next((l for l in report['lines'] if l['line_id']==report.get('model_line_id')),None)
    parsed.asset_locators={'listing_title':dict(kind='image',page=1,bbox=model_line['bbox'] if model_line else [0.,0.,1.,1.])}
    conditions=[condition('quote_kind','价格性质','用户截图资料，不代表当前实时到手价'),condition('ocr_revision','核对版本',report['revision']),
        condition('ocr_model_version','OCR模型',report['model_version']),condition('price_kind','图中金额类型',PRICE_KINDS[body['price_kind']]),
        condition('capture_time','截图拍摄时间','未核实；上传时间不是拍摄时间'),condition('confirmation','核对来源','用户已核对；可能包含手工修改，不等于独立审核或结算验证'),
        condition('original_ocr_text','框选区域OCR原文',selected['text'] if selected else '未定位到文字，用户手工填写并引用全图'),
        condition('preview_sha256','坐标所对应的预览SHA256',report['preview_sha256']),condition('purchase_conditions','附加条件',body.get('conditions_text') or '未核实')]
    conditions.extend(price_scope(model))
    eligible=(body['price_kind'] in ('listed','coupon','member') and body.get('amount') is not None
              and Decimal(body['amount']) > 0 and 'ambiguous' not in model.attributes.values())
    if body.get('amount') is not None:
        q=dict(quote_key=asset['asset_id']+'_'+str(report['revision']),amount=body['amount'],currency=body['currency'],listing_sku=None,offer_sku=None,seller=None,
            availability=None,valid_until=None,market=None,quote_kind='screenshot_claim',selection='screenshot_confirmed' if eligible else 'not_total_price' if body['price_kind'] in ('installment','deposit') else 'unknown_terms',
            checkout_verified=False,asset_id=asset['asset_id'],ocr_revision=report['revision'],
            configuration=price_configuration(model, PRICE_KINDS[body['price_kind']]))
        parsed.price_quotes=[q]
        if eligible:parsed.facts=[Fact('purchase_cost',PRICE_KINDS[body['price_kind']],dict(kind='money',amount=body['amount'],currency=body['currency']),selected['text'] if selected else '用户手工核对图中报价',conditions)]
    return parsed
