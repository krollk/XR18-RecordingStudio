"""Conservative bounded web research costs, separate from acoustic analysis.

Rates checked against the official GPT-6 Luna/Sol model pages, 2026-11-12.
Reservations cover the documented full input limit, long-context surcharge,
explicit output ceiling and tool-call ceiling. No budget is reset here.
"""
WEB_MODEL = 'gpt-6-luna'
MAX_INPUT = 922000


def web_reservation(output_tokens, tool_calls):
    if not 0 < output_tokens <= 16000 or not 0 < tool_calls <= 3:
        raise ValueError('Unbounded web research request rejected.')
    return MAX_INPUT * .25 / 1_000_000 + output_tokens * .75 / 1_000_000 + tool_calls * .01


def response_cost(model, usage, outputs):
    rates={'gpt-6-luna':(.1,.5,.01),'gpt-6.1-sol':(2,10,.1)}
    if model not in rates:
        raise ValueError('No verified response price for '+model)
    inp,out,cached_rate=rates[model]
    n,m=usage['input_tokens'],usage['output_tokens']
    details=usage.get('input_tokens_details') or {}
    cached=details.get('cached_tokens') or 0
    written=details.get('cache_write_tokens') or 0
    if not 0 <= cached+written <= n:
        raise ValueError('Provider token details conflict with total input usage.')
    multiplier=2 if n>272000 else 1
    output_multiplier=1.5 if n>272000 else 1
    fee=.01*sum(item.get('type')=='web_search_call' for item in outputs)
    estimate=((n-cached-written)*inp+cached*cached_rate+written*inp*1.25)*multiplier/1_000_000+m*out*output_multiplier/1_000_000+fee
    guard=n*inp*2.5/1_000_000+m*out*1.5/1_000_000+fee
    return estimate,max(estimate,guard)
