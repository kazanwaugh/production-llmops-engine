import asyncio
from dataclasses import asdict
from time import perf_counter

import httpx

from .semantic_cache import Answer, eligible, embed, intent, scope_id

ACCESS = "Open a ticket in staging-access. Include your team, namespace, and sponsor. An authorized reviewer grants time-limited access."
PASSWORD = "Open the account portal, select Reset Password, and follow the verification prompt. Contact the service desk if you cannot sign in."


class Agent:
    def __init__(self,settings,cache,tracer):
        self.settings=settings
        self.cache=cache
        self.tracer=tracer
        self.totals={"queries":0,"hits":0,"saved_ms":0.0,"saved_usd":0.0}

    async def generate(self,query,topic):
        start=perf_counter()
        with self.tracer.start_as_current_span("generation") as span:
            with self.tracer.start_as_current_span("runbook tool") as tool:
                tool.set_attribute("tool.name","policy_lookup")
                await asyncio.sleep(.01)
                answer={"staging_access":ACCESS,"password_reset":PASSWORD}.get(topic)
                tool.set_attribute("tool.result", "found" if answer else "no_static_match")
            if self.settings.openai_key and answer:
                async with httpx.AsyncClient(timeout=15,trust_env=False) as client:
                    response=await client.post("https://api.openai.com/v1/chat/completions",
                        headers={"Authorization":"Bearer "+self.settings.openai_key},
                        json={"model":self.settings.live_model,"temperature":0,"max_completion_tokens":250,
                              "messages":[{"role":"system","content":"Summarize this public runbook without inventing facts. "+answer},
                                          {"role":"user","content":{"staging_access":"How do I request staging Kubernetes access?",
                                                                  "password_reset":"How do I reset my password?"}[topic]}]})
                response.raise_for_status()
                payload=response.json()
                text=payload["choices"][0]["message"]["content"]
                usage=payload["usage"]
                prompt,completion=usage["prompt_tokens"],usage["completion_tokens"]
                usd=(prompt*self.settings.input_usd_per_million+completion*self.settings.output_usd_per_million)/1e6
                span.set_attribute("gen_ai.model",self.settings.live_model)
                span.set_attribute("usage.kind","provider_reported")
            else:
                await asyncio.sleep(.10)
                text=answer or "This demo has no verified static answer for that request. Ask about staging access or a password reset."
                prompt,completion=len(query.split()),len(text.split())
                usd=0.0
                span.set_attribute("gen_ai.model","local runbook fixture")
                span.set_attribute("usage.kind","word_count_estimate")
            span.set_attribute("gen_ai.usage.input_tokens",prompt)
            span.set_attribute("gen_ai.usage.output_tokens",completion)
            span.set_attribute("cost.usd",usd)
        return Answer(text,prompt,completion,usd,(perf_counter()-start)*1000)

    async def chat(self,message,tenant,session_id,force_refresh,private):
        start=perf_counter()
        safe=eligible(message,False,private)
        topic=intent(message) if safe else None
        allowed=safe and not force_refresh
        mode=self.settings.live_model if self.settings.openai_key else "local"
        scope=scope_id(tenant,mode,topic)
        with self.tracer.start_as_current_span("agent request") as root:
            root.set_attribute("cache.eligible",allowed)
            root.set_attribute("session.id_hash",scope_id(tenant,"session",session_id))
            trace_id=f"{root.get_span_context().trace_id:032x}"
            answer=None
            similarity=-1.0
            lookup_ms=0.0
            if allowed:
                with self.tracer.start_as_current_span("semantic cache lookup") as child:
                    with self.tracer.start_as_current_span("embedding"):
                        vector=embed(message)
                    lookup=perf_counter()
                    answer,similarity=await self.cache.get(scope,vector,self.settings.threshold)
                    lookup_ms=(perf_counter()-lookup)*1000
                    child.set_attribute("cache.hit",answer is not None)
                    child.set_attribute("cache.similarity",similarity)
            cached=answer is not None
            if not answer:
                # Caller-controlled private or dynamic data stays on the local fixture path.
                if self.settings.openai_key and not safe:
                    with self.tracer.start_as_current_span("generation") as span:
                        span.set_attribute("usage.kind","local policy response")
                        answer=Answer("Please use the approved internal support channel for this request.",0,0,0.0,0.0)
                else:
                    answer=await self.generate(message,topic)
                if allowed:
                    with self.tracer.start_as_current_span("cache store"):
                        await self.cache.set(scope,vector,answer,self.settings.ttl)
            self.totals["queries"]+=1
            self.totals["hits"]+=int(cached)
            if cached:
                self.totals["saved_ms"]+=max(0,answer.generation_ms-lookup_ms)
                self.totals["saved_usd"]+=answer.usd
            root.set_attribute("cache.hit",cached)
            root.set_attribute("cost.usd",0.0 if cached else answer.usd)
            root.set_attribute("latency.ms",(perf_counter()-start)*1000)
        return {**asdict(answer),"state":"HIT" if cached else "MISS" if allowed else "BYPASS",
                "cached":cached,"usd":0.0 if cached else answer.usd,
                "tokens_saved":answer.prompt_tokens+answer.completion_tokens if cached else 0,
                "similarity":max(0,similarity) if allowed else None,"trace_id":trace_id,
                "lookup_ms":round(lookup_ms,3),"latency_ms":round((perf_counter()-start)*1000,3),
                "metrics":self.totals.copy()}
