from openai import OpenAI

from app.config import get_settings


def llm_client():
    s = get_settings()
    if not s.llm_base_url:
        return None
    return OpenAI(base_url=s.llm_base_url, api_key=s.llm_api_key or "not-needed")


def complete(prompt: str) -> str | None:
    client = llm_client()
    if client is None:
        return None
    s = get_settings()
    try:
        r = client.chat.completions.create(
            model=s.llm_model,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You assist a cyber-fraud grievance workflow. "
                        "Never freeze accounts, never promise recovery, never reveal other cases."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
        )
        return r.choices[0].message.content
    except Exception:
        return None
