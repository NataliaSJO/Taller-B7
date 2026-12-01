from langchain_aws import ChatBedrockConverse

model = ChatBedrockConverse(
    model="mistral.ministral-3-8b-instruct",
    region_name="eu-west-1",
    temperature=0,
    max_tokens=200
)

texto = """
Producto: Azvalor Iberia FI
Entidad: Azvalor Asset Management, SGIIC, S.A.
Código ISIN: ES0112616000
Fecha de documento: 9 de enero de 2026
"""

prompt = f"""
Extrae únicamente el código ISIN del siguiente texto:

{texto}
"""

respuesta = model.invoke(prompt)

print("Respuesta:", respuesta.content)
print("Tokens:", respuesta.usage_metadata)
print("Metadatos:", respuesta.response_metadata)