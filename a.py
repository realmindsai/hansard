import llm

model = llm.get_model("qwen2.5:1.5b")
# Optional, you can configure the key in other ways:
response = model.prompt("6 surprising names for a pet pelican")
print(response.text())
