"""Sends messages to the LLM: Ollama on this laptop, or Groq online.

Replies are "streamed": we get them piece by piece while they are being written.
"""
import base64
import io
import json
import re

import httpx

from app import config

CONTEXT = 6144  # how much text the local model can hold at once (in tokens)


class LLMError(Exception):
    """A problem with the LLM, written so that the user can understand it."""


def stream_llm(system, user):
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    if config.LLM_PROVIDER == "groq":
        yield from _stream_groq(messages)
    else:
        yield from _stream_ollama(messages)


def warm_up():
    """Loads the local model early, so the first question is not slow."""
    if config.LLM_PROVIDER != "ollama":
        return
    try:
        httpx.post(
            f"{config.OLLAMA_URL}/api/chat",
            json={"model": config.OLLAMA_MODEL, "messages": [], "keep_alive": "30m",
                  "options": {"num_ctx": CONTEXT}},
            timeout=180,
        )
    except httpx.HTTPError:
        pass  # the real question will show a helpful message


def _stream_ollama(messages):
    body = {
        "model": config.OLLAMA_MODEL,
        "messages": messages,
        "stream": True,
        "keep_alive": "30m",  # stay loaded between questions
        # Temperature 0 means: stick to the facts, no creativity.
        # num_predict is the longest reply allowed.
        "options": {"temperature": 0, "num_ctx": CONTEXT, "num_predict": 2000},
    }
    try:
        with httpx.stream("POST", f"{config.OLLAMA_URL}/api/chat", json=body, timeout=180) as response:
            if response.status_code == 404:
                raise LLMError(f"The model {config.OLLAMA_MODEL} is not downloaded in Ollama.")
            response.raise_for_status()
            for line in response.iter_lines():
                if line:
                    yield json.loads(line).get("message", {}).get("content", "")
    except httpx.HTTPError:
        raise LLMError("Could not reach Ollama. Check that the Ollama app is running.")


def _stream_groq(messages):
    body = {
        "model": config.GROQ_MODEL,
        "messages": messages,
        "temperature": 0,
        "reasoning_effort": "low",
        "stream": True,
    }
    try:
        with httpx.stream(
            "POST",
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {config.GROQ_API_KEY}"},
            json=body,
            timeout=60,
        ) as response:
            if response.status_code == 429:  # too many requests
                raise LLMError("The free Groq limit is reached. Wait a minute and try again.")
            if response.status_code >= 400:
                raise LLMError(f"Groq returned an error ({response.status_code}).")
            for line in response.iter_lines():
                if line.startswith("data: ") and line != "data: [DONE]":
                    choices = json.loads(line[6:]).get("choices") or [{}]
                    yield choices[0].get("delta", {}).get("content") or ""
    except httpx.HTTPError:
        raise LLMError("Could not reach Groq. Check your internet connection.")


def read_image_with_groq(picture):
    """Asks a Groq vision model to copy out the text of a picture (a PIL image)."""
    picture.thumbnail((1600, 1600))  # smaller pictures upload faster
    buffer = io.BytesIO()
    picture.convert("RGB").save(buffer, "JPEG", quality=85)
    url = "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()
    body = {
        "model": config.GROQ_VISION_MODEL,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": "Copy out all the text in this image exactly. Output only that text. "
                                     "If there is no text, describe the image in a few sentences."},
            {"type": "image_url", "image_url": {"url": url}},
        ]}],
        "temperature": 0,
        "reasoning_effort": "none",
        "max_completion_tokens": 2000,
    }
    try:
        response = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {config.GROQ_API_KEY}"},
            json=body,
            timeout=60,
        )
    except httpx.HTTPError:
        raise LLMError("Could not reach Groq to read the image.")
    if response.status_code == 429:
        raise LLMError("The free Groq limit is reached. Wait a minute and try again.")
    if response.status_code >= 400:
        raise LLMError(f"Groq could not read the image ({response.status_code}).")
    text = response.json()["choices"][0]["message"]["content"] or ""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
