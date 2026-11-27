"""Bounded decoder for SOCPK's publicly served chart interchange format.

Independent Python interoperability implementation. Reference checks use the
publisher's browser decoder; neither Node nor downloaded code runs in production.
The format uses seeded affine transforms, signed varints and delta-coded points.
"""
import base64
import math
import struct

VERSION='socpk-chart-wire-1'


def decode_chart(payload, max_values=4096):
    if not isinstance(payload,str) or len(payload)>349528:raise ValueError('Invalid chart size')
    try:raw=base64.b64decode(payload,validate=True)
    except (ValueError,TypeError) as exc:raise ValueError('Invalid chart encoding') from exc
    if not 6<=len(raw)<=262144 or raw[0] not in (1,2):raise ValueError('Unsupported chart format')
    pos=5;state=struct.unpack_from('<I',raw,1)[0]^0x9E3779B9
    def random():
        nonlocal state
        state=(state+0x6D2B79F5)&0xffffffff
        t=((state^(state>>15))*(state|1))&0xffffffff
        t=(t^((t+(((t^(t>>7))*(t|61))&0xffffffff))&0xffffffff))&0xffffffff
        return ((t^(t>>14))&0xffffffff)/4294967296
    def unsigned():
        nonlocal pos
        value=0
        for shift in range(0,56,7):
            if pos>=len(raw):raise ValueError('Truncated chart')
            b=raw[pos];pos+=1;value|=(b&127)<<shift
            if b<128:
                if value>2**53-1:raise ValueError('Chart integer overflow')
                return value
        raise ValueError('Invalid chart integer')
    def signed():
        n=unsigned();return n//2 if n%2==0 else -n//2
    sy=random()*1.8+.6;oy=(random()*2-1)*5000
    sx=random()*1.8+.6;ox=(random()*2-1)*5000
    count=unsigned()
    if count>max_values:raise ValueError('Chart exceeds value limit')
    values=[];a=b=0
    for _ in range(count):
        if raw[0]==1:
            jx=(random()*2-1)*2500;jy=(random()*2-1)*2500
            a+=signed();b+=signed();values.append([(a/10000-ox-jx)/sx,(b/10000-oy-jy)/sy])
        else:
            jitter=(random()*2-1)*2500
            values.append((signed()/10000-oy-jitter)/sy)
    if pos!=len(raw):raise ValueError('Unexpected chart trailing bytes')
    flat=[v for row in values for v in row] if raw[0]==1 else values
    if not all(math.isfinite(v) and abs(v)<1e12 for v in flat):raise ValueError('Nonfinite chart')
    return values
