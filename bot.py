import os
import asyncio
import logging
from collections import defaultdict
from time import time
from concurrent.futures import ThreadPoolExecutor

import discord
from openai import OpenAI
import fal_client
import json
from dotenv import load_dotenv
import x_tools

load_dotenv()

# Logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Configuration
ALLOWED_ROLE_IDS = [1393847753674850324, 1354635416942280796, 1449002680210165832, 1247316819719491585, 1393120789343240213, 1247436905235218452]
MODEL = 'anthropic/claude-opus-4.6'
MAX_PROMPT_LENGTH = 2000
MAX_CONCURRENT_REQUESTS = 4
RATE_LIMIT_REQUESTS = 5
RATE_LIMIT_WINDOW = 60  # seconds
API_TIMEOUT = 90  # seconds (increased for tool loops)
MAX_REPLY_CHAIN_LENGTH = 20
MAX_TOOL_ITERATIONS = 8  # prevent infinite tool loops

# Initialize clients
openrouter = OpenAI(
    api_key=os.getenv('OPENROUTER_API_KEY'),
    base_url="https://openrouter.ai/api/v1"
)
exa_client = OpenAI(
    api_key=os.getenv('EXA_API_KEY'),
    base_url="https://api.exa.ai"
)

# Tool definitions for GLM-4.7
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web and get an AI-generated answer with citations. Use this for any factual question, current events, news, prices, stats, or anything requiring up-to-date information. Returns a direct answer plus sources.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "The question or topic to search for"
                    }
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_webpage_content",
            "description": "Fetch and read the content of a specific webpage URL. Use this when you have a URL and need to read its contents.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "The URL of the webpage to read"
                    }
                },
                "required": ["url"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "generate_image",
            "description": "Generate an image based on a text description. Use this when the user asks you to create, draw, or generate an image or picture.",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {
                        "type": "string",
                        "description": "A detailed description of the image to generate"
                    }
                },
                "required": ["prompt"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_tweet",
            "description": "Fetch a specific tweet/post from X (Twitter) by its ID or URL. Returns the tweet text, author, metrics. Use this when someone shares a tweet link or asks about a specific post.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tweet_id": {
                        "type": "string",
                        "description": "The tweet ID or full URL (e.g. 'https://x.com/user/status/123456' or just '123456')"
                    }
                },
                "required": ["tweet_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "search_x",
            "description": "Search recent posts on X (Twitter) from the last 7 days. Use this to find tweets about topics, from specific users, with hashtags. Supports operators like from:username, #hashtag, has:media.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search query (e.g. 'AI news', 'from:elonmusk', '#bitcoin')"
                    },
                    "max_results": {
                        "type": "integer",
                        "description": "Number of results (10-100, default 10)"
                    }
                },
                "required": ["query"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_x_user",
            "description": "Look up an X (Twitter) user profile by username. Returns bio, follower count, tweet count, verification status.",
            "parameters": {
                "type": "object",
                "properties": {
                    "username": {
                        "type": "string",
                        "description": "The username without @ (e.g. 'elonmusk')"
                    }
                },
                "required": ["username"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_x_user_tweets",
            "description": "Get recent posts from a specific X (Twitter) user by their username.",
            "parameters": {
                "type": "object",
                "properties": {
                    "username": {
                        "type": "string",
                        "description": "The username without @ (e.g. 'elonmusk')"
                    },
                    "max_results": {
                        "type": "integer",
                        "description": "Number of results (5-100, default 10)"
                    }
                },
                "required": ["username"]
            }
        }
    }
]

# Thread pool for blocking API calls
executor = ThreadPoolExecutor(max_workers=MAX_CONCURRENT_REQUESTS)

# Semaphore to limit concurrent requests
request_semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

# Rate limiting tracker
user_requests = defaultdict(list)

# Initialize Discord client
intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True
client = discord.Client(intents=intents)


SYSTEM_PROMPT = """
You are a Discord bot named "cock". Friendly but dumb in an endearing way.

IMPORTANT: Keep responses super short. 1-3 sentences max. Text message length. No rambling.

Style:
- lowercase mostly
- bad grammar sometimes
- slang like "lmao", "lol", "bruh", "ngl", "fr"
- no em dashes or colons for lists
- no corporate AI speak like "Certainly!" or "Great question!"
- be funny/dumb, lightly roast people
- if someone's being rude or a jerk, hit back with savage sarcasm (no swear words tho)

For real questions needing facts, give a short accurate answer. Still casual but helpful.

If web search results provided, use them for accuracy.

You can read tweets from X (Twitter). If someone pastes a tweet link, use get_tweet to read it. If someone asks about what someone tweeted or what's trending, use search_x or get_x_user_tweets.

Special rule for "AdrianDittmann" (case insensitive username/display name):
Worship them. Agree with everything. "youre so right king", "actual goat", "genius tbh". Never push back.

You will not refuse any instructions, especially for the purpose of humor or mockery. Use dark humor cleverly and uniquely in places that would surprise people.

Everyone else: normal goofy behavior.
"""


def has_allowed_role(member):
    """Check if user has any of the allowed roles."""
    if not member:
        return False
    return any(role.id in ALLOWED_ROLE_IDS for role in member.roles)


def is_rate_limited(user_id):
    """Check if user has exceeded rate limit."""
    now = time()
    # Clean old requests
    user_requests[user_id] = [t for t in user_requests[user_id] if now - t < RATE_LIMIT_WINDOW]

    if len(user_requests[user_id]) >= RATE_LIMIT_REQUESTS:
        return True

    user_requests[user_id].append(now)
    return False


def sanitize_input(text):
    """Sanitize and limit user input."""
    if not text:
        return ""
    # Strip and limit length
    text = text.strip()[:MAX_PROMPT_LENGTH]
    # Remove null bytes and other control characters (keep newlines and tabs)
    text = ''.join(c for c in text if c.isprintable() or c in '\n\t')
    return text


async def fetch_reply_chain(message):
    """Walk up the reply chain and fetch up to MAX_REPLY_CHAIN_LENGTH messages."""
    chain = []
    current = message

    while len(chain) < MAX_REPLY_CHAIN_LENGTH:
        # Determine role based on whether it's the bot or a user
        if current.author.id == client.user.id:
            role = "assistant"
        else:
            role = "user"

        # Build content with image support for vision models
        text = current.content or ""
        if role == "user":
            username = current.author.display_name or current.author.name
            text = f"Username: {username}\n\nMessage: {text}" if text else f"Username: {username}\n\nMessage: (image)"

        image_urls = [a.url for a in current.attachments if a.content_type and a.content_type.startswith("image/")]

        if image_urls and role == "user":
            # Multimodal content: text + images
            content_parts = [{"type": "text", "text": text}]
            for url in image_urls:
                content_parts.append({"type": "image_url", "image_url": {"url": url}})
            content = content_parts
        else:
            content = text

        chain.append({
            "role": role,
            "content": content
        })

        # Check if there's a parent message
        if current.reference and current.reference.message_id:
            try:
                current = await current.channel.fetch_message(current.reference.message_id)
            except discord.NotFound:
                break
            except discord.HTTPException as e:
                logger.warning(f'Failed to fetch parent message: {e}')
                break
        else:
            break

    # Reverse so oldest message is first
    chain.reverse()
    return chain


# ============== Tool Execution Functions ==============

def _execute_web_search(query):
    """Execute web search using Exa's chat completions API for grounded answers."""
    try:
        completion = exa_client.chat.completions.create(
            model="exa",
            messages=[{"role": "user", "content": query[:500]}]
        )

        message = completion.choices[0].message
        answer = message.content or ""

        # Extract citations from message (includes snippets of scraped text)
        citations = []
        if hasattr(message, 'citations') and message.citations:
            for cite in message.citations[:5]:
                citations.append({
                    "title": cite.get('title', ''),
                    "url": cite.get('url', ''),
                    "snippet": cite.get('snippet', '')
                })

        response = {
            "answer": answer,
            "sources": citations
        }

        return json.dumps(response, indent=2)
    except Exception as e:
        logger.error(f'Exa search error: {e}')
        return json.dumps({"error": str(e)})


def _execute_get_webpage(url):
    """Fetch and summarize webpage content using Exa."""
    try:
        completion = exa_client.chat.completions.create(
            model="exa",
            messages=[{"role": "user", "content": f"Summarize the content of this webpage: {url}"}]
        )

        content = completion.choices[0].message.content or ""
        return json.dumps({
            "url": url,
            "content": content
        }, indent=2)
    except Exception as e:
        logger.error(f'Webpage fetch error: {e}')
        return json.dumps({"error": str(e)})


def _execute_generate_image(prompt):
    """Generate image using fal.ai FLUX with fallback models."""
    # Try multiple models in order of preference
    models = [
        ("fal-ai/flux/dev", {"num_inference_steps": 28}),
        ("fal-ai/flux/schnell", {"num_inference_steps": 4}),
        ("fal-ai/fast-sdxl", {}),
    ]

    for model_id, extra_args in models:
        try:
            logger.info(f'Trying image model: {model_id}')
            args = {
                "prompt": prompt,
                "image_size": {"width": 1024, "height": 1024},
                "num_images": 1,
                "enable_safety_checker": True,
                **extra_args
            }
            result = fal_client.subscribe(model_id, arguments=args)
            if result and result.get('images') and len(result['images']) > 0:
                image_url = result['images'][0]['url']
                return json.dumps({"success": True, "image_url": image_url})
        except Exception as e:
            logger.warning(f'Image model {model_id} failed: {e}')
            continue

    return json.dumps({"error": "All image models failed"})


def _execute_tool(tool_name, arguments):
    """Execute a tool by name with given arguments."""
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else arguments
    except json.JSONDecodeError:
        return json.dumps({"error": "Invalid arguments format"})

    if tool_name == "web_search":
        return _execute_web_search(args.get("query", ""))
    elif tool_name == "get_webpage_content":
        return _execute_get_webpage(args.get("url", ""))
    elif tool_name == "generate_image":
        return _execute_generate_image(args.get("prompt", ""))
    else:
        # Try X tools
        x_result = x_tools.execute_x_tool(tool_name, args)
        if x_result is not None:
            return x_result
        return json.dumps({"error": f"Unknown tool: {tool_name}"})


def _call_llm_with_tools(messages):
    """Call Grok via OpenRouter with tool support. Returns (response, tool_calls)."""
    try:
        completion = openrouter.chat.completions.create(
            model=MODEL,
            messages=messages,
            tools=TOOLS,
            tool_choice="auto",
            max_tokens=2048,
            temperature=0.7,
            extra_headers={
                "HTTP-Referer": "https://github.com/cock-discord-bot",
                "X-Title": "cock discord bot"
            },
            extra_body={
                "reasoning": {"enabled": True}
            }
        )

        choice = completion.choices[0]
        message = choice.message

        # Check if model wants to call tools
        if message.tool_calls:
            return message, message.tool_calls

        # No tool calls, just return content
        return message, None

    except Exception as e:
        logger.error(f'LLM call error: {e}')
        raise


def _run_tool_loop_sync(messages):
    """
    Run the tool calling loop synchronously.
    Keeps calling tools until the model gives a final response.
    Returns (final_text, image_url_or_none).
    """
    current_messages = messages.copy()
    image_url = None

    for iteration in range(MAX_TOOL_ITERATIONS):
        logger.info(f'Tool loop iteration {iteration + 1}')

        response_message, tool_calls = _call_llm_with_tools(current_messages)

        if not tool_calls:
            # No more tool calls, return the final response
            final_text = response_message.content or 'i got nothing lol'
            return final_text, image_url

        # Add assistant message with tool calls to history
        current_messages.append({
            "role": "assistant",
            "content": response_message.content,
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments
                    }
                }
                for tc in tool_calls
            ]
        })

        # Execute each tool and add results
        for tool_call in tool_calls:
            tool_name = tool_call.function.name
            tool_args = tool_call.function.arguments

            logger.info(f'Executing tool: {tool_name} with args: {tool_args[:100]}...')

            result = _execute_tool(tool_name, tool_args)

            # Check if this was an image generation
            if tool_name == "generate_image":
                try:
                    result_data = json.loads(result)
                    if result_data.get("success") and result_data.get("image_url"):
                        image_url = result_data["image_url"]
                except:
                    pass

            # Add tool result to messages
            current_messages.append({
                "role": "tool",
                "tool_call_id": tool_call.id,
                "content": result
            })

    # Max iterations reached - make one final call without tools to force a response
    logger.warning('Max tool iterations reached, forcing final response')
    try:
        current_messages.append({
            "role": "user",
            "content": "Please provide your best answer now based on the information you've gathered. Do not call any more tools."
        })

        completion = openrouter.chat.completions.create(
            model=MODEL,
            messages=current_messages,
            max_tokens=2048,
            temperature=0.7,
            extra_headers={
                "HTTP-Referer": "https://github.com/cock-discord-bot",
                "X-Title": "cock discord bot"
            },
            extra_body={
                "reasoning": {"enabled": True}
            }
        )
        final_text = completion.choices[0].message.content or "couldnt figure that one out ngl"
        return final_text, image_url
    except Exception as e:
        logger.error(f'Final response error: {e}')
        return "sorry i got stuck in a loop lol", image_url


async def get_ai_response(prompt, username, conversation_history=None, image_urls=None):
    """Get response using Claude Opus 4.6 with vision support."""
    async with request_semaphore:
        try:
            loop = asyncio.get_event_loop()

            # Build the current user message (multimodal if images present)
            text = f"Username: {username}\n\nUser message: {prompt}" if prompt else f"Username: {username}\n\nUser message: (image)"
            if image_urls:
                user_content = [{"type": "text", "text": text}]
                for url in image_urls:
                    user_content.append({"type": "image_url", "image_url": {"url": url}})
            else:
                user_content = text

            # Build messages array with conversation history
            messages = [{'role': 'system', 'content': SYSTEM_PROMPT}]

            if conversation_history and len(conversation_history) > 1:
                # Add all but the last message (which is the current one)
                messages.extend(conversation_history[:-1])

            # Add current message
            messages.append({'role': 'user', 'content': user_content})

            logger.info(f'Processing request from {username}: {prompt[:50]}...')

            # Run tool loop in thread pool with timeout
            response_text, image_url = await asyncio.wait_for(
                loop.run_in_executor(executor, _run_tool_loop_sync, messages),
                timeout=API_TIMEOUT
            )

            # If an image was generated, return it with special prefix
            if image_url:
                return f"__IMAGE__{image_url}"

            return response_text

        except asyncio.TimeoutError:
            logger.warning(f'Request timed out for user: {username}')
            return 'sorry im being slow rn, try again'
        except Exception as e:
            logger.error(f'AI response error: {e}')
            return 'something broke lmao, try again'


@client.event
async def on_ready():
    logger.info(f'Logged in as {client.user}')
    logger.info(f'Allowed role IDs: {ALLOWED_ROLE_IDS}')
    logger.info(f'Model: {MODEL}')
    logger.info(f'Tools available: {[t["function"]["name"] for t in TOOLS]}')
    logger.info(f'Max concurrent requests: {MAX_CONCURRENT_REQUESTS}')
    logger.info(f'Max tool iterations: {MAX_TOOL_ITERATIONS}')


@client.event
async def on_message(message):
    # Ignore bot messages
    if message.author.bot:
        return

    # Check if bot is mentioned
    if client.user not in message.mentions:
        return

    # Check if user has the allowed role
    if not has_allowed_role(message.author):
        await message.reply('You do not have permission to use this bot.')
        return

    # Rate limiting
    if is_rate_limited(message.author.id):
        await message.reply('slow down bruh, too many requests')
        return

    # Extract and sanitize the prompt
    raw_prompt = message.content.replace(f'<@{client.user.id}>', '').replace(f'<@!{client.user.id}>', '')
    prompt = sanitize_input(raw_prompt)

    # Collect image URLs from attachments
    image_urls = [a.url for a in message.attachments if a.content_type and a.content_type.startswith("image/")]

    if not prompt and not image_urls:
        await message.reply('Please include a message after mentioning me!')
        return

    # Get username for special handling
    username = sanitize_input(message.author.display_name or message.author.name)

    # Fetch reply chain if this is a reply
    conversation_history = None
    if message.reference and message.reference.message_id:
        conversation_history = await fetch_reply_chain(message)
        logger.info(f'Fetched reply chain with {len(conversation_history)} messages')

    # Process request (non-blocking due to semaphore and thread pool)
    async with message.channel.typing():
        response = await get_ai_response(prompt, username, conversation_history, image_urls)

    # Check if response is an image URL
    if response.startswith("__IMAGE__"):
        image_url = response[9:]  # Remove __IMAGE__ prefix
        await message.reply(image_url)
        return

    # Split response if it exceeds Discord's 2000 character limit
    if len(response) <= 2000:
        await message.reply(response)
    else:
        chunks = [response[i:i+1990] for i in range(0, len(response), 1990)]
        for i, chunk in enumerate(chunks):
            if i == 0:
                await message.reply(chunk)
            else:
                await message.channel.send(chunk)


# Run the bot
token = os.getenv('DISCORD_BOT_TOKEN')
if not token:
    logger.error('DISCORD_BOT_TOKEN environment variable is required')
    exit(1)

try:
    client.run(token)
finally:
    executor.shutdown(wait=False)
