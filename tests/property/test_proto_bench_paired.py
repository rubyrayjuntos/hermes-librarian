from hypothesis import given
from hypothesis import strategies as st
from scripts.proto_bench_paired import compare, evidence_signature


@given(st.lists(st.integers(min_value=1,max_value=100000),max_size=30),st.text())
def test_signatures_preserve_order_and_bytes(ids,text):
    rendered=''.join(f'<span id="{i}">x</span>' for i in ids)
    sig=evidence_signature(rendered,'ok',None,len(ids),[])
    assert sig['ordered_ids']==ids
    assert all(compare(sig,sig).values())
    changed=evidence_signature(rendered+text+'!', 'ok',None,len(ids),[])
    assert not compare(sig,changed)['sha256']
    if ids != ids[::-1]:
        rev=evidence_signature(''.join(f'<span id="{i}">x</span>' for i in ids[::-1]),'ok',None,len(ids),[])
        assert not compare(sig,rev)['ordered_ids']

@given(st.sampled_from(['ok','empty','timeout','error']), st.sampled_from(['ok','empty','timeout','error']))
def test_status_difference_even_for_identical_empty_bytes(left,right):
    a=evidence_signature('',left,None,0,[])
    b=evidence_signature('',right,None,0,[])
    assert compare(a,b)['status']==(left==right)
