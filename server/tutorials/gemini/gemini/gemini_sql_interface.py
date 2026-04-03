from google import genai
from google.genai import types
import requests

GEMINI_API_KEY="AIzaSyAnwCsao1WMBSw3IkFhbJNT9HIUvuPJXCw"

client = genai.Client(api_key=GEMINI_API_KEY)

def get_sql_function_schema():
    return {
        "name": "query_data",
        "description": "Run SQL query on local SQLite database.",
        "parameters": {
            "type": "object",
            "properties": {
                "sql": {
                    "type": "string",
                    "description": "SQL query to execute."
                }
            },
            "required": ["sql"]
        }
    }

def ask_gemini_sql_question(question: str, api_key: str, return_debug=False):
    from google import genai
    from google.genai import types

    debug_log = []
    client = genai.Client(api_key=api_key)

    tools = types.Tool(function_declarations=[get_sql_function_schema()])
    config = types.GenerateContentConfig(tools=[tools])

    response = client.models.generate_content(
        model="gemini-2.0-flash",
        contents=question,
        config=config,
    )

    try:
        call = response.candidates[0].content.parts[0].function_call
        if call is None:
            raise ValueError("No function call returned")

        tool_args = call.args
        debug_log.append(f"🔧 Tool called: {call.name}")
        debug_log.append(f"🧠 SQL:\n{tool_args['sql']}")

        # Send to MCP server
        result = requests.post("http://127.0.0.1:6000/mcp-call/query_data", json=tool_args)
        result_text = result.json()[0]["text"]
        debug_log.append(f"📦 MCP response:\n{result_text[:500]}")  # Trim long responses

        from google.genai.types import Content, Part, FunctionCall, FunctionResponse

        final_response = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=[
                Content(role="user", parts=[Part(text=question)]),
                Content(role="model", parts=[Part(function_call=FunctionCall(name=call.name, args=tool_args))]),
                Content(role="function", parts=[Part(function_response=FunctionResponse(name=call.name, response={"result": result_text}))])
            ]
        )

        if return_debug:
            return final_response.text, "\n\n".join(debug_log)
        else:
            return final_response.text

    except Exception as e:
        debug_log.append(f"⚠️ Error: {e}")
        if return_debug:
            return response.text or "Gemini could not interpret the question.", "\n\n".join(debug_log)
        else:
            return response.text or "Gemini could not interpret the question."
