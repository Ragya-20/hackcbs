"""
slang_to_pitch.py

This module converts informal loan requests into professional investor pitches using
Google's Gemini AI model. It handles the transformation of colloquial language
into structured, business-appropriate communication.
"""

import os
import json
from typing import Optional, Dict, Any
import google.generativeai as genai

# Load Gemini API key from environment or a local .env file (if present).
# Prefer the environment variable `GENAI_API_KEY`. If not set, try to read a
# top-level `.env` file (simple key=value parser). Do NOT keep real keys in
# source control; see README for security guidance.
GENAI_API_KEY = os.getenv("GENAI_API_KEY")
if not GENAI_API_KEY:
    env_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")
    if os.path.exists(env_path):
        try:
            with open(env_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if "=" in line:
                        k, v = line.split("=", 1)
                        k = k.strip()
                        v = v.strip().strip('"').strip("'")
                        if k == "GENAI_API_KEY" and v:
                            GENAI_API_KEY = v
                            break
        except Exception:
            # ignore read errors; we'll fallback later
            GENAI_API_KEY = None

# Model name (can be overridden via environment)
GENAI_MODEL = os.getenv("GENAI_MODEL", "gemini-2.5-flash")

# Try to initialize the Gemini client only if we have an API key.
GENAI_AVAILABLE = False
model = None
if GENAI_API_KEY:
    try:
        genai.configure(api_key=GENAI_API_KEY)
        model = genai.GenerativeModel(GENAI_MODEL)
        GENAI_AVAILABLE = True
    except Exception as e:
        # Do not raise here; fall back to a local deterministic parser when called.
        print(f"Warning: Failed to initialize Gemini model: {e}")
        GENAI_AVAILABLE = False

def slang_to_pitch(user_text: str) -> Dict[str, str]:
    """
    Convert informal loan request text into a professional pitch.

    Args:
        user_text: The informal or colloquial loan request text

    Returns:
        Dict containing the original text and professional pitch

    Raises:
        ValueError: If the input text is empty or invalid
        RuntimeError: If the API call fails
    """
    if not user_text or not user_text.strip():
        raise ValueError("Input text cannot be empty")

    prompt = f'''
Convert the following informal or slang loan request into a professional investor-ready pitch.
Focus on extracting key information like loan amount, purpose, and business details if present.

Input:
"{user_text}"

Output (in JSON format):
{{
    "original_text": "{user_text}",
    "professional_pitch": "Provide the professional pitch here.",
    "extracted_info": {{
        "loan_amount": "amount if mentioned",
        "purpose": "purpose if mentioned",
        "business_type": "type of business if mentioned"
    }}
}}
'''
    # If Gemini is configured and available, call it. Otherwise fall back to a
    # simple deterministic parser that extracts amount and purpose.
    if GENAI_AVAILABLE and model is not None:
        try:
            response = model.generate_content(prompt)
            text = getattr(response, "text", "") or str(response)

            if not text:
                raise RuntimeError("Empty response from API")

            # Attempt to extract JSON from response text
            start = text.find("{")
            end = text.rfind("}") + 1
            if start != -1 and end != -1:
                json_text = text[start:end]
                result = json.loads(json_text)
                return {
                    "original_text": user_text,
                    "professional_pitch": result.get("professional_pitch", text),
                    "extracted_info": result.get("extracted_info", {})
                }
            # If LLM returned no JSON, return raw text as pitch
            return {
                "original_text": user_text,
                "professional_pitch": text,
                "extracted_info": {}
            }
        except Exception as e:
            # Log warning and fall through to deterministic fallback
            print(f"Warning: Gemini call failed, falling back to local parser: {e}")

    # Local deterministic fallback: very simple mapping for demo
    import re
    m = re.search(r"(\d+[\,\d]*)", user_text)
    amount = None
    if m:
        try:
            amount = int(m.group(1).replace(",", ""))
        except ValueError:
            amount = None

    # crude purpose detection
    low = user_text.lower()
    purpose = "small business" if any(w in low for w in ("shop", "dukaan", "store", "business", "kirana")) else "personal"
    pitch_text = f"I am seeking a loan of ₹{amount or 'N/A'} to start/scale a {purpose}. I will manage operations personally and propose a short-term repayment schedule depending on the agreed interest rate."
    return {
        "original_text": user_text,
        "professional_pitch": pitch_text,
        "extracted_info": {"loan_amount": amount, "purpose": purpose}
    }

def _format_output(result: Dict[str, Any]) -> str:
    """Format the result dictionary into a readable string."""
    output = []
    output.append("🎯 Professional Pitch:")
    output.append(result["professional_pitch"])
    
    if info := result.get("extracted_info"):
        output.append("\n📊 Extracted Information:")
        for key, value in info.items():
            if value and value != key:  # Only show if there's meaningful info
                output.append(f"- {key.replace('_', ' ').title()}: {value}")
    
    return "\n".join(output)


if __name__ == "__main__":
    # Single-shot CLI: process one user input and exit after printing the result.
    print("💬 Slang to Pitch Converter — enter a single request; the program will exit after responding.\n")
    try:
        user_input = input("Enter a slang loan request: ").strip()
        if not user_input:
            print("❌ No input provided. Exiting.")
        else:
            result = slang_to_pitch(user_input)
            print("\n" + _format_output(result))
            print("-" * 60)

    except KeyboardInterrupt:
        print("\nGoodbye! 👋")
    except Exception as e:
        print(f"❌ Error: {str(e)}")

