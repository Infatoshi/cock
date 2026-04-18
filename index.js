import 'dotenv/config';
import { Client, GatewayIntentBits, Partials } from 'discord.js';
import Groq from 'groq-sdk';

// Configuration
const ALLOWED_ROLE_ID = '1393847753674850324';
const MODEL = 'moonshotai/kimi-k2-instruct-0905';

// Initialize GROQ client (uses GROQ_API_KEY from environment)
const groq = new Groq();

// Initialize Discord client
const client = new Client({
  intents: [
    GatewayIntentBits.Guilds,
    GatewayIntentBits.GuildMessages,
    GatewayIntentBits.MessageContent,
  ],
  partials: [Partials.Message, Partials.Channel],
});

// Check if user has the allowed role
function hasAllowedRole(member) {
  if (!member) return false;
  return member.roles.cache.has(ALLOWED_ROLE_ID);
}

// Get response from Kimi K2 via GROQ
async function getAIResponse(prompt, username) {
  try {
    const completion = await groq.chat.completions.create({
      model: MODEL,
      messages: [
        {
          role: 'system',
          content: 'You are a helpful assistant in a Discord server. Be concise, friendly, and helpful. Keep responses under 2000 characters to fit Discord message limits.',
        },
        {
          role: 'user',
          content: prompt,
        },
      ],
      max_tokens: 1024,
      temperature: 0.7,
    });

    return completion.choices[0]?.message?.content || 'Sorry, I could not generate a response.';
  } catch (error) {
    console.error('GROQ API error:', error);
    return `Error: ${error.message}`;
  }
}

// Handle messages where bot is mentioned
client.on('messageCreate', async (message) => {
  // Ignore bot messages
  if (message.author.bot) return;

  // Check if bot is mentioned
  if (!message.mentions.has(client.user)) return;

  // Check if user has the allowed role
  if (!hasAllowedRole(message.member)) {
    await message.reply('You do not have permission to use this bot.');
    return;
  }

  // Extract the prompt (remove the bot mention)
  const prompt = message.content
    .replace(new RegExp(`<@!?${client.user.id}>`, 'g'), '')
    .trim();

  if (!prompt) {
    await message.reply('Please include a message after mentioning me!');
    return;
  }

  // Show typing indicator
  await message.channel.sendTyping();

  // Get AI response
  const response = await getAIResponse(prompt, message.author.username);

  // Split response if it exceeds Discord's 2000 character limit
  if (response.length <= 2000) {
    await message.reply(response);
  } else {
    // Split into chunks
    const chunks = response.match(/[\s\S]{1,1990}/g) || [];
    for (let i = 0; i < chunks.length; i++) {
      if (i === 0) {
        await message.reply(chunks[i]);
      } else {
        await message.channel.send(chunks[i]);
      }
    }
  }
});

// Bot ready event
client.on('ready', () => {
  console.log(`Logged in as ${client.user.tag}`);
  console.log(`Allowed role ID: ${ALLOWED_ROLE_ID}`);
  console.log(`Using model: ${MODEL}`);
});

// Error handling
client.on('error', (error) => {
  console.error('Discord client error:', error);
});

// Login with token from environment
const token = process.env.DISCORD_BOT_TOKEN;
if (!token) {
  console.error('DISCORD_BOT_TOKEN environment variable is required');
  process.exit(1);
}

client.login(token);
