import asyncio
from dotenv import load_dotenv
from ai_core_client import call_sap_llm

load_dotenv()

async def simple_smoke_test():
    print("📡 Sending simple ping to SAP AI Core...")
    try:
        # A completely basic test prompt requiring minimal token usage
        response = await call_sap_llm(
            system_prompt="You are a helpful assistant that responds in valid JSON.", 
            user_prompt="Say the word 'Connection Successful' and nothing else."
        )
        print(f"\n🟢 [SUCCESS] AI Hub Response:\n{response.strip()}")
    except Exception as e:
        print(f"\n🔴 [FAILURE] Could not reach AI Core.")
        print(f"Error details: {e}")

if __name__ == "__main__":
    asyncio.run(simple_smoke_test())