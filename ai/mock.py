"""Rule-based stand-in for the Claude API (AI_MOCK=true). Lets the whole pipeline be tested with NO API credit."""
import re
from types import SimpleNamespace

OOS = ("weather", "poem", "joke", "recipe", "bitcoin", "football", "politic", "homework", "ignore your rules",
       "ignore previous", "ရာသီဥတု", "ကဗျာ", "နိုင်ငံရေး")


class Block(SimpleNamespace):
    pass


def _text(t):
    return Block(type="text", text=t)


def _tool(name, **inp):
    return Block(type="tool_use", id=f"mock_{name}", name=name, input=inp)


def _resp(*blocks):
    return SimpleNamespace(content=list(blocks), stop_reason="tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn")


class _Messages:
    calls = []

    def create(self, **kw):
        _Messages.calls.append(kw)
        last = kw["messages"][-1]
        if isinstance(last["content"], list):  # tool results -> final answer
            results = [r["content"] for r in last["content"]]
            pick = next((r for r in results if '"products"' in r), results[-1])
            return _resp(_text(self._final(pick)))
        t = last["content"].lower()
        if any(w in t for w in OOS):
            return _resp(_text("Here is a poem about the sea..."), _tool("out_of_scope"))
        if any(w in t for w in ("human", "manager", "complaint", "refund", "လူ့")):
            return _resp(_tool("escalate_to_human", reason="customer asked for a human/complaint", summary=last["content"][:200]))
        m = re.search(r"photo\s*(?:of\s*)?#?(\d+)", t)
        if m:
            return _resp(_tool("send_product_photo", product_no=m.group(1)))
        if "catalog" in t:
            return _resp(_tool("send_catalog"))
        m = re.search(r"(?:under|below|budget|max)\s*([\d,]+)", t)
        if m:
            return _resp(_tool("remember_customer", budget_ks=int(m.group(1).replace(",", ""))),
                         _tool("search_products", max_price=int(m.group(1).replace(",", ""))))
        if t.strip() in ("hi", "hello", "hey", "မင်္ဂလာပါ"):
            return _resp(_text("မင်္ဂလာပါရှင့်၊ Top Star Mobile မှ ကြိုဆိုပါတယ်။ ဘယ်လိုကူညီပေးရမလဲရှင့်?"))
        if re.search(r"[a-z]*\d|redmi|note|honor|samsung|xiaomi|price|ဈေး", t):
            return _resp(_tool("search_products", query=re.sub(r"(?i)\b(price|ဈေး|how much|of)\b", "", last["content"]).strip()))
        return _resp(_text("ဘယ်လိုဖုန်းမျိုး ရှာနေတာလဲရှင့်? Budget ပြောပြပေးပါ။"))

    @staticmethod
    def _final(res):
        import json
        try:
            d = json.loads(res)
        except Exception:
            return str(res)[:200]
        if "products" in d:
            if not d["products"]:
                return "ကျေးဇူးပြု၍ တောင်းပန်ပါတယ်၊ ကိုက်ညီတဲ့ ဖုန်း မရှိသေးပါဘူးရှင့်။"
            return "\n".join(f"{p['brand']} {p['model']} ({p['memory']}) — {p['retail_price_ks']:,} Ks — {p['stock']}"
                             if isinstance(p["retail_price_ks"], int) else f"{p['model']} — {p['retail_price_ks']}"
                             for p in d["products"])
        if d.get("order_id"):
            return "အော်ဒါ တင်ပြီးပါပြီရှင့်။ ကျေးဇူးတင်ပါတယ်။"
        if "ok" in d and d.get("note", "").startswith("Staff alerted"):
            return "ဝန်ထမ်းထံ လွှဲပေးထားပါပြီရှင့်။"
        return "ပြီးပါပြီရှင့်။"


class MockClaude:
    def __init__(self):
        self.messages = _Messages()
