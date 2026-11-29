"""A basic OpenAI chat in your terminal. Run: python chat.py"""

import os
from pathlib import Path

from dotenv import load_dotenv
from openai import APIError, OpenAI

MODEL = "gpt-6-luna"
SYSTEM_PROMPT = "You are a helpful assistant. Keep your answers clear and concise."


def main():
    load_dotenv(Path(__file__).with_name(".env"))
    if not os.getenv("OPENAI_API_KEY", "").strip():
        print("Add your OPENAI_API_KEY to .env, then run this script again.")
        return

    client = OpenAI(timeout=30, max_retries=1)
    history = []  # Keeps this conversation in memory until you exit.
    print("Chat ready. Type 'exit' or 'quit' to stop.")

    while True:
        try:
            question = input("\nYou: ").strip()
            if question.lower() in {"exit", "quit"}:
                break
            if not question:
                continue

            user_message = {"role": "user", "content": question}
            response = client.responses.create(
                model=MODEL,
                instructions=SYSTEM_PROMPT,
                input=history + [user_message],
                max_output_tokens=500,
                reasoning={"effort": "none"},
                store=False,
            )
            answer = response.output_text
            if not answer:
                print("Assistant: No text was returned. Please try again.")
                continue

            print(f"\nAssistant: {answer}")
            history.extend([user_message, {"role": "assistant", "content": answer}])
        except APIError as error:
            print(f"OpenAI request failed ({type(error).__name__}). Check your key and API billing.")
        except (KeyboardInterrupt, EOFError):
            break

    print("\nGoodbye!")


if __name__ == "__main__":
    main()
