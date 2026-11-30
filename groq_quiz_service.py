"""
Backend Groq API service for generating AI-powered waste segregation quizzes.

Loads credentials exclusively from backend environment variables (.env).
Validates all LLM output, randomizes question and option ordering, and falls back
to a curated, validated question bank if Groq is unavailable or returns invalid data.
"""

import json
import logging
import os
import random
import re
from typing import Any, Dict, List, Optional, Tuple

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

DEFAULT_GROQ_MODEL = "openai/gpt-oss-20b"
QUIZ_QUESTION_COUNT = 5
OPTIONS_PER_QUESTION = 4

# Curated, validated fallback bank grounded in Solid Waste Management Rules (2016)
# and Swachh Bharat Mission household segregation guidelines.
# Includes upgraded 4-option versions of WasteDash's original onboarding questions.
FALLBACK_QUESTION_BANK: List[Dict[str, Any]] = [
    {
        "question": "Where should banana peels, apple cores, and used coffee grounds be placed?",
        "options": [
            "In the Green Wet Waste bin (Organic / Biodegradable)",
            "In the Blue Dry Waste bin with cardboard",
            "In a wrapped Sanitary Waste pouch",
            "In the Domestic Hazardous / E-waste bag",
        ],
        "correct_index": 0,
        "explanation": "Fruit peels, vegetable scraps, and coffee grounds are biodegradable organic waste. Placing them in the Green Wet Waste bin allows them to be turned into compost or biogas.",
        "category": "Wet Waste",
    },
    {
        "question": "You finished a cardboard delivery box and rinsed out a plastic water bottle. Where do they belong?",
        "options": [
            "In the Green Wet Waste bin",
            "In the Blue Dry Waste bin (Recyclable)",
            "Mixed together with cooked food leftovers",
            "Wrapped in newspaper as Sanitary Waste",
        ],
        "correct_index": 1,
        "explanation": "Clean, dry cardboard and rinsed plastic bottles are recyclable dry waste and belong in the Blue Dry Waste bin so they can be upcycled.",
        "category": "Dry Waste",
    },
    {
        "question": "What is the correct protocol for disposing of used sanitary items such as diapers and pads?",
        "options": [
            "Toss them loosely into the Blue Dry Waste bin",
            "Flush them down the household toilet",
            "Wrap securely in newspaper or a paper pouch, mark with a red dot/cross, and keep as Sanitary Waste",
            "Place them in the Green Wet Waste bin for composting",
        ],
        "correct_index": 2,
        "explanation": "Sanitary waste must always be wrapped securely in newspaper or a biodegradable pouch and marked for separate safe disposal to protect sanitation workers from infection.",
        "category": "Sanitary Waste",
    },
    {
        "question": "You have a pizza box whose bottom half is heavily soaked with cheese and oil, while the lid is clean and dry. What is the best way to segregate it?",
        "options": [
            "Put the entire greasy box into the Blue Dry Waste bin",
            "Tear off the clean dry lid for the Blue Dry Waste bin, and compost/dispose the oil-soaked bottom separately from clean recyclables",
            "Wash the cardboard box with soap and put it in the Green bin",
            "Put the entire box into Sanitary Waste",
        ],
        "correct_index": 1,
        "explanation": "Grease and food oil contaminate paper recycling batches. Only clean, dry cardboard belongs in the Blue Dry Waste bin; oil-soaked cardboard should be kept out of dry recyclables.",
        "category": "Contamination & Preparation",
    },
    {
        "question": "How should you dispose of dead AA batteries and an expired strip of household medicine?",
        "options": [
            "Mix them into the Green Wet Waste bin",
            "Place them loose in the Blue Dry Waste bin with plastics",
            "Keep them separate as Domestic Hazardous / E-Waste for designated safe collection",
            "Flush the medicines and throw the batteries in wet waste",
        ],
        "correct_index": 2,
        "explanation": "Batteries contain toxic heavy metals and expired medicines can contaminate soil and water. Both are domestic hazardous/e-waste and must be kept separate from wet and dry waste.",
        "category": "Domestic Hazardous / E-Waste",
    },
    {
        "question": "Before placing an empty milk carton or yogurt tub into the Blue Dry Waste bin, what should you do?",
        "options": [
            "Empty it, give it a quick rinse, and let it drain dry",
            "Leave leftover liquid inside so it weighs more",
            "Stuff wet vegetable peels inside the container",
            "Wrap it in red-marked newspaper as sanitary waste",
        ],
        "correct_index": 0,
        "explanation": "Food and dairy residue spoils dry recyclables, attracts pests, and makes paper/cardboard in the same bin unrecyclable. Rinsing and draining containers keeps dry waste clean.",
        "category": "Contamination & Preparation",
    },
    {
        "question": "Where should garden trimmings, fallen dry leaves, and crushed eggshells be placed?",
        "options": [
            "In the Blue Dry Waste bin",
            "In the Green Wet Waste bin (Biodegradable / Organic)",
            "In the Sanitary Waste pouch",
            "In the E-Waste collection box",
        ],
        "correct_index": 1,
        "explanation": "Fallen leaves, garden trimmings, and eggshells are organic biodegradable matter that enrich compost when placed in the Green Wet Waste bin.",
        "category": "Wet Waste",
    },
    {
        "question": "A glass jar broke in your kitchen. What is the safest way to prepare it for waste collection?",
        "options": [
            "Toss the loose shards directly into the Green Wet Waste bin",
            "Drop loose shards into a thin plastic bag with dry paper",
            "Wrap the shards securely in thick newspaper or a rigid box, label it clearly as 'Broken Glass', and hand it over safely",
            "Flush the small shards down the kitchen sink",
        ],
        "correct_index": 2,
        "explanation": "Loose broken glass poses a severe injury risk to waste collectors. Wrapping shards in thick paper or a sturdy box and clearly labeling it protects collection partners.",
        "category": "Domestic Hazardous / E-Waste",
    },
]

_SCENARIO_THEMES = [
    "kitchen organics and food scraps (peels, coffee grounds, cooked leftovers, eggshells)",
    "rinsing and preparing dry recyclables (plastic bottles, milk packets, metal cans, glass jars)",
    "food-contaminated paper vs clean paper (oily pizza boxes, used tissues, newspapers, cardboard)",
    "sanitary waste safe wrapping and marking (diapers, sanitary pads, bandages, cotton swabs)",
    "domestic hazardous waste and household e-waste (expired medicines, batteries, CFL bulbs, old cables)",
    "sharp objects and broken glass safety for waste collectors",
    "common segregation mistakes (plastic liners in wet waste, multi-layer wrappers, garden waste)",
    "doorstep handover readiness and avoiding cross-contamination between bins",
]


def _get_groq_config() -> Tuple[Optional[str], str]:
    """Load Groq API credentials exclusively from backend environment variables."""
    load_dotenv()
    api_key = (os.getenv("GROQ_API_KEY") or "").strip()
    model = (os.getenv("GROQ_MODEL") or DEFAULT_GROQ_MODEL).strip() or DEFAULT_GROQ_MODEL
    return (api_key or None), model


def _build_quiz_prompt(selected_themes: List[str]) -> Tuple[str, str]:
    system_prompt = (
        "You are a certified household waste management educator following India's Solid Waste Management "
        "Rules (2016) and Swachh Bharat Mission waste segregation standards. "
        "Core factual guidelines:\n"
        "- Wet Waste (Green Bin): biodegradable organic waste (food scraps, peels, coffee grounds, eggshells, "
        "cooked leftovers, garden trimmings). Never include plastic bags, foil, or milk packets.\n"
        "- Dry Waste (Blue Bin): clean, dry recyclables (flattened cardboard, newspapers, rinsed plastic "
        "bottles/containers, aluminum/metal cans, clean glass). Keep out oil-soaked cardboard and soiled tissues.\n"
        "- Sanitary Waste (Wrapped & Red-Marked): used sanitary pads, diapers, bandages, used cotton/wipes. "
        "Must be wrapped securely in newspaper/paper pouch and marked with a red dot/cross; never flushed or mixed.\n"
        "- Domestic Hazardous & E-Waste (Separate safe handover): batteries, expired medicines, bulbs, paint, "
        "electronics/cables, and securely wrapped labeled broken glass.\n\n"
        "You MUST respond ONLY with a valid JSON object matching the exact schema requested. "
        "No markdown fences, no commentary outside JSON."
    )

    themes_bullet = "\n".join(f"- {theme}" for theme in selected_themes)
    user_prompt = (
        f"Generate exactly {QUIZ_QUESTION_COUNT} unique, practical, everyday household waste segregation "
        f"multiple-choice questions for a new WasteDash customer.\n"
        f"Cover these {len(selected_themes)} distinct practical scenarios (1 question per scenario):\n{themes_bullet}\n\n"
        "Requirements for EVERY question:\n"
        "1. Realistic, clear household scenario (not overly academic).\n"
        "2. Exactly 4 distinct, plausible answer options.\n"
        "3. Exactly 1 unambiguously correct answer (0-based integer `correct_index` in 0..3); the other 3 options MUST be clearly incorrect under the guidelines.\n"
        "4. A concise, accurate 1-2 sentence `explanation` explaining WHY the correct answer is right.\n"
        "5. Do not repeat questions or duplicate options.\n"
        f"6. The `questions` JSON array MUST contain exactly {QUIZ_QUESTION_COUNT} objects.\n\n"
        "Return strictly this JSON structure:\n"
        "{\n"
        '  "questions": [\n'
        "    {\n"
        '      "question": "string",\n'
        '      "options": ["option A", "option B", "option C", "option D"],\n'
        '      "correct_index": 0,\n'
        '      "explanation": "string",\n'
        '      "category": "Wet Waste | Dry Waste | Sanitary Waste | Domestic Hazardous / E-Waste | Contamination & Preparation"\n'
        "    }\n"
        "  ]\n"
        "}"
    )
    return system_prompt, user_prompt


def _extract_json_payload(raw_text: str) -> Any:
    """Parse JSON from model output, tolerating accidental markdown code fences."""
    if not raw_text or not isinstance(raw_text, str):
        raise ValueError("Empty response from Groq API")

    cleaned = raw_text.strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # Strip ```json ... ``` fences if present
    fenced = re.search(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", cleaned, re.DOTALL)
    if fenced:
        return json.loads(fenced.group(1))

    # Extract outermost JSON object
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end > start:
        return json.loads(cleaned[start : end + 1])

    raise ValueError("Could not parse valid JSON from Groq response")


def validate_quiz_questions(
    raw_data: Any, expected_count: int = QUIZ_QUESTION_COUNT
) -> List[Dict[str, Any]]:
    """
    Validate generated quiz payload and return a clean list of `expected_count` questions.
    Raises ValueError if the payload does not meet strict quality & schema rules.
    """
    if isinstance(raw_data, dict):
        items = raw_data.get("questions")
    elif isinstance(raw_data, list):
        items = raw_data
    else:
        raise ValueError("Quiz payload must be a JSON object with 'questions' or a JSON list")

    if not isinstance(items, list) or len(items) < expected_count:
        raise ValueError(f"Expected at least {expected_count} questions, got {len(items) if isinstance(items, list) else type(items).__name__}")

    validated: List[Dict[str, Any]] = []
    seen_questions = set()

    for idx, item in enumerate(items):
        if not isinstance(item, dict):
            continue

        question = str(item.get("question", "")).strip()
        if len(question) < 12:
            continue
        q_norm = re.sub(r"\s+", " ", question.lower())
        if q_norm in seen_questions:
            continue

        raw_options = item.get("options")
        if not isinstance(raw_options, list) or len(raw_options) != OPTIONS_PER_QUESTION:
            continue

        options = [str(opt).strip() for opt in raw_options]
        if any(not opt for opt in options):
            continue
        if len({opt.lower() for opt in options}) != OPTIONS_PER_QUESTION:
            continue

        # Determine correct_index (support integer index or exact correct_answer string)
        correct_index = item.get("correct_index")
        if isinstance(correct_index, bool) or not isinstance(correct_index, int):
            if isinstance(correct_index, str) and correct_index.strip().isdigit():
                correct_index = int(correct_index.strip())
            else:
                correct_ans = str(item.get("correct_answer", "")).strip()
                if correct_ans in options:
                    correct_index = options.index(correct_ans)
                else:
                    # Case-insensitive fallback match
                    lower_opts = [o.lower() for o in options]
                    if correct_ans and correct_ans.lower() in lower_opts:
                        correct_index = lower_opts.index(correct_ans.lower())
                    else:
                        continue

        if not (0 <= correct_index < OPTIONS_PER_QUESTION):
            continue

        explanation = str(item.get("explanation", "")).strip()
        if len(explanation) < 12:
            continue

        category = str(item.get("category", "Waste Segregation")).strip() or "Waste Segregation"

        seen_questions.add(q_norm)
        validated.append(
            {
                "question": question,
                "options": options,
                "correct_index": int(correct_index),
                "explanation": explanation,
                "category": category,
            }
        )
        if len(validated) == expected_count:
            break

    if len(validated) != expected_count:
        raise ValueError(
            f"Validation failed: only {len(validated)} valid unique questions found (required {expected_count})"
        )

    return validated


def randomize_quiz_questions(
    questions: List[Dict[str, Any]], rng: Optional[random.Random] = None
) -> List[Dict[str, Any]]:
    """
    Randomize both question order and option order per question,
    preserving `correct_index` accuracy and assigning stable IDs q1..qN.
    """
    rand = rng if rng is not None else random.SystemRandom()
    shuffled_questions = [dict(q) for q in questions]
    rand.shuffle(shuffled_questions)

    randomized: List[Dict[str, Any]] = []
    for position, q in enumerate(shuffled_questions, start=1):
        indexed_opts = list(enumerate(q["options"]))
        rand.shuffle(indexed_opts)

        new_options = [opt_text for _, opt_text in indexed_opts]
        orig_correct = int(q["correct_index"])
        new_correct_index = next(
            new_i for new_i, (orig_i, _) in enumerate(indexed_opts) if orig_i == orig_correct
        )

        randomized.append(
            {
                "id": f"q{position}",
                "question": q["question"],
                "options": new_options,
                "correct_index": new_correct_index,
                "explanation": q["explanation"],
                "category": q.get("category", "Waste Segregation"),
            }
        )

    return randomized


def get_fallback_quiz_questions(
    num_questions: int = QUIZ_QUESTION_COUNT, rng: Optional[random.Random] = None
) -> List[Dict[str, Any]]:
    """Return `num_questions` validated, randomized questions from the curated fallback bank."""
    rand = rng if rng is not None else random.SystemRandom()
    pool = [dict(q) for q in FALLBACK_QUESTION_BANK]
    rand.shuffle(pool)
    selected = validate_quiz_questions(pool[:num_questions], expected_count=num_questions)
    return randomize_quiz_questions(selected, rng=rand)


def _call_groq_api(api_key: str, model: str, system_prompt: str, user_prompt: str) -> str:
    """Execute Groq chat completion request. Separated for clean unit testing."""
    from groq import Groq

    client = Groq(api_key=api_key, timeout=20.0, max_retries=1)
    kwargs: Dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.7,
        "max_tokens": 4096,
    }
    try:
        completion = client.chat.completions.create(
            response_format={"type": "json_object"},
            **kwargs,
        )
    except Exception as first_err:
        # Some models may reject response_format; retry once without it if it's a bad-request style error
        err_msg = str(first_err).lower()
        if "response_format" in err_msg or "json_object" in err_msg:
            completion = client.chat.completions.create(**kwargs)
        else:
            raise

    content = completion.choices[0].message.content if completion.choices else ""
    return content or ""


def generate_waste_segregation_quiz(
    num_questions: int = QUIZ_QUESTION_COUNT,
    rng: Optional[random.Random] = None,
) -> Dict[str, Any]:
    """
    Generate exactly `num_questions` randomized waste segregation MCQs via Groq API.
    Automatically falls back to the validated hardcoded bank on any error or invalid output.

    Returns:
        {
            "questions": [...],
            "source": "groq" | "fallback",
            "model": str,
            "fallback_reason": Optional[str],
        }
    """
    rand = rng if rng is not None else random.SystemRandom()
    api_key, model = _get_groq_config()

    if not api_key:
        logger.warning("GROQ_API_KEY not configured; using validated fallback quiz.")
        return {
            "questions": get_fallback_quiz_questions(num_questions=num_questions, rng=rand),
            "source": "fallback",
            "model": "fallback",
            "fallback_reason": "GROQ_API_KEY not configured",
        }

    themes = list(_SCENARIO_THEMES)
    rand.shuffle(themes)
    selected_themes = themes[:num_questions]
    system_prompt, user_prompt = _build_quiz_prompt(selected_themes)

    try:
        raw_response = _call_groq_api(api_key, model, system_prompt, user_prompt)
        parsed = _extract_json_payload(raw_response)
        validated = validate_quiz_questions(parsed, expected_count=num_questions)
        randomized = randomize_quiz_questions(validated, rng=rand)
        return {
            "questions": randomized,
            "source": "groq",
            "model": model,
            "fallback_reason": None,
        }
    except Exception as exc:
        logger.warning("Groq quiz generation failed (%s); falling back to curated bank.", type(exc).__name__)
        return {
            "questions": get_fallback_quiz_questions(num_questions=num_questions, rng=rand),
            "source": "fallback",
            "model": "fallback",
            "fallback_reason": f"{type(exc).__name__}: {exc}",
        }
