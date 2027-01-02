/**
 * KaiSpeak Official Cloudflare Worker Gateway (Gemini AI + Commercial Neural TTS)
 *
 * Environment Secrets (Configure in Cloudflare Dashboard -> Worker -> Settings -> Variables & Secrets):
 *   1. GEMINI_API_KEY      : Google Gemini API Key (existing)
 *   2. AZURE_SPEECH_KEY    : (Recommended, 500k chars/mo FREE) Microsoft Azure AI Speech Key
 *   3. AZURE_SPEECH_REGION : e.g. "eastus" or "eastasia" (matches your Azure Speech resource)
 *   4. OPENAI_API_KEY      : (Optional alternative to Azure) OpenAI API Key for gpt-4o-mini-tts / tts-1
 *
 * Routes:
 *   - GET /?action=tts&text=Hello&role=kai&rate=160   -> Returns cached audio/mpeg (MP3) Neural Voice
 *   - POST /?model=gemini-3.5-flash                   -> Proxies Gemini generateContent (existing)
 */

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type, Authorization",
};

function escapeXml(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&apos;");
}

function mapRoleToAzureVoice(role) {
  switch ((role || "").toLowerCase()) {
    case "grandpa":
      return "en-US-ChristopherNeural";
    case "dad":
      return "en-US-GuyNeural";
    case "kai":
    case "kid":
    case "boy":
      return "en-US-AnaNeural";
    case "mom":
      return "en-US-JennyNeural";
    case "grandma":
    case "teacher":
    default:
      return "en-US-AriaNeural";
  }
}

function mapRateToProsody(rate) {
  const r = Number(rate) || 160;
  if (r < 130) return "-20%";
  if (r < 150) return "-10%";
  if (r > 185) return "+8%";
  return "-4%";
}

async function handleNeuralTts(request, env, ctx, url) {
  const text = (url.searchParams.get("text") || "").trim().slice(0, 600);
  if (!text) {
    return new Response(JSON.stringify({ error: "Missing text parameter" }), {
      status: 400,
      headers: { ...CORS_HEADERS, "Content-Type": "application/json" },
    });
  }

  const role = (url.searchParams.get("role") || "kai").trim().toLowerCase();
  const rate = url.searchParams.get("rate") || "160";

  // 1. Cloudflare Edge Cache check (same phrase = $0 cost!)
  const cache = caches.default;
  const cacheKey = new Request(url.toString(), { method: "GET" });
  const cachedResp = await cache.match(cacheKey);
  if (cachedResp) {
    const hitHeaders = new Headers(cachedResp.headers);
    Object.entries(CORS_HEADERS).forEach(([k, v]) => hitHeaders.set(k, v));
    hitHeaders.set("X-KaiSpeak-TTS-Cache", "HIT");
    return new Response(cachedResp.body, { status: 200, headers: hitHeaders });
  }

  let audioBuffer = null;

  // 2. Primary: Microsoft Azure AI Speech (500,000 chars/month FREE, then $15/1M chars)
  if (env.AZURE_SPEECH_KEY && env.AZURE_SPEECH_REGION) {
    const voice = mapRoleToAzureVoice(role);
    const prosodyRate = mapRateToProsody(rate);
    const ssml = `<speak version='1.0' xml:lang='en-US'><voice xml:lang='en-US' name='${voice}'><prosody rate='${prosodyRate}'>${escapeXml(text)}</prosody></voice></speak>`;

    const azureResp = await fetch(
      `https://${env.AZURE_SPEECH_REGION}.tts.speech.microsoft.com/cognitiveservices/v1`,
      {
        method: "POST",
        headers: {
          "Ocp-Apim-Subscription-Key": env.AZURE_SPEECH_KEY,
          "Content-Type": "application/ssml+xml",
          "X-Microsoft-OutputFormat": "audio-24khz-48kbitrate-mono-mp3",
          "User-Agent": "KaiSpeak-Cloudflare-TTS",
        },
        body: ssml,
      }
    );

    if (azureResp.ok) {
      audioBuffer = await azureResp.arrayBuffer();
    }
  }

  // 3. Fallback: OpenAI TTS if OPENAI_API_KEY is configured
  if (!audioBuffer && env.OPENAI_API_KEY) {
    const oaVoice = role === "dad" || role === "grandpa" ? "onyx" : "nova";
    const oaResp = await fetch("https://api.openai.com/v1/audio/speech", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.OPENAI_API_KEY}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        model: "tts-1",
        voice: oaVoice,
        input: text,
        response_format: "mp3",
        speed: Number(rate) < 140 ? 0.85 : 0.96,
      }),
    });
    if (oaResp.ok) {
      audioBuffer = await oaResp.arrayBuffer();
    }
  }

  if (!audioBuffer || audioBuffer.byteLength < 100) {
    return new Response(
      JSON.stringify({
        error: "Neural TTS not configured or upstream unavailable",
        hint: "Set AZURE_SPEECH_KEY + AZURE_SPEECH_REGION (or OPENAI_API_KEY) in Cloudflare Worker Secrets.",
      }),
      {
        status: 503,
        headers: { ...CORS_HEADERS, "Content-Type": "application/json" },
      }
    );
  }

  const outHeaders = {
    ...CORS_HEADERS,
    "Content-Type": "audio/mpeg",
    "Cache-Control": "public, max-age=2592000", // Cache 30 days at Edge
    "X-KaiSpeak-TTS-Cache": "MISS",
  };

  const response = new Response(audioBuffer, { status: 200, headers: outHeaders });
  ctx.waitUntil(cache.put(cacheKey, response.clone()));
  return response;
}

export default {
  async fetch(request, env, ctx) {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS_HEADERS });
    }

    const url = new URL(request.url);
    const action = url.searchParams.get("action") || "";

    // Neural TTS Route
    if (action === "tts" || url.pathname.endsWith("/tts")) {
      return handleNeuralTts(request, env, ctx, url);
    }

    // Existing Gemini AI Proxy Route
    if (request.method === "POST") {
      const model = url.searchParams.get("model") || "gemini-3.5-flash";
      const geminiUrl = `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(
        model
      )}:generateContent?key=${encodeURIComponent(env.GEMINI_API_KEY || "")}`;

      const upstream = await fetch(geminiUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: await request.text(),
      });

      const respHeaders = new Headers(upstream.headers);
      Object.entries(CORS_HEADERS).forEach(([k, v]) => respHeaders.set(k, v));
      return new Response(upstream.body, {
        status: upstream.status,
        headers: respHeaders,
      });
    }

    return new Response(JSON.stringify({ status: "ok", service: "KaiSpeak AI & Neural TTS Gateway" }), {
      headers: { ...CORS_HEADERS, "Content-Type": "application/json" },
    });
  },
};
