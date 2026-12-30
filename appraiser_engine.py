import os
from openai import OpenAI

from offer_formula import calculate_mao

# 1. Initialize the Client
# Ensure your OPENAI_API_KEY is set in your environment variables
client = OpenAI(api_key="sk-PROPER-KEY-FROM-OPENAI-GOES-HERE")

def ai_offer_analyst(arv, repairs, year_built, sqft, ownership_years, mao):
    prompt = f"""
You are a Senior Residential Appraiser and Investment Analyst. 
Speak with clinical objectivity and professional authority.

This is a FIRST-PASS offer justification.

Inputs:
- After Repair Value (ARV): ${arv:,.0f}
- Calculated Max Offer: ${mao:,.2f}
- Estimated Repairs: ${repairs:,.0f}
- Year Built: {year_built}
- Square Footage: {sqft}
- Ownership Years: {ownership_years}

Instructions:
1. Explain why this offer is conservative based on the age of the property ({year_built}) and current market risk.
2. Explain how the 70% of ARV limit protects the deal if repairs run over.
3. Identify 1 specific risk common to houses from {year_built} (e.g., cast iron pipes, electrical, foundation) that justifies this price point.
4. End with: "This analysis is generated via The Royce Protocol. Professional inspection required."
"""

    response = client.chat.completions.create(
        model="gpt-4o-mini", # Using the 2026 standard for fast reasoning
        messages=[{"role": "system", "content": "You are a professional real estate specialist."},
                  {"role": "user", "content": prompt}],
        temperature=0.3
    )

    return response.choices[0].message.content

def main():
    print("--- THE ROYCE PROTOCOL v1.0 ---")
    
    # Inputs
    arv = float(input("Enter ARV: "))
    repairs = float(input("Enter Estimated Repairs: "))
    year_built = int(input("Enter Year Built: "))
    sqft = int(input("Enter Square Footage: "))
    ownership_years = int(input("Years of Ownership: "))
    
    # Calculation
    mao = calculate_mao(arv, repairs)

    # AI Reasoning
    print("\nGenerating Expert Justification...\n")
    justification = ai_offer_analyst(arv, repairs, year_built, sqft, ownership_years, mao)

    # Output
    print("="*40)
    print(f"FINAL MAO: ${mao:,.2f}")
    print("="*40)
    print(justification)

if __name__ == "__main__":
    main()