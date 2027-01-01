"""Chat with the agent in the terminal, as if you were a customer on WhatsApp.

    python chat.py                  # uses a test number
    python chat.py 9876543210       # pretend to be this customer
"""
import sys

from app import workers
from app.agent import SaatchiAgent


def main():
    phone = sys.argv[1] if len(sys.argv) > 1 else "+919000000001"
    agent = SaatchiAgent()
    print(f"Saatchi test chat for {agent.worker['business']}. You are customer {phone}. Type 'exit' to stop.\n")
    while True:
        try:
            msg = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if msg.lower() in {"exit", "quit"}:
            break
        if msg:
            print("Saatchi:", agent.handle_message(phone, msg), "\n")


if __name__ == "__main__":
    with workers.acting_for(workers.RAVI):
        main()
