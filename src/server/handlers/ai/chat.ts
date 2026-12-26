import { createClient } from '@supabase/supabase-js';
import { createHash, randomBytes } from 'node:crypto';
import type { VercelRequest, VercelResponse } from '@vercel/node';
import {
  type CatalogProduct,
  type ConversationTurn,
  type ConversationContext,
  type UserIntent,
  type FilterResult,
  classifyUserIntent,
  mergeConversationContext,
  filterAndRankCatalogProducts,
  generateGroundedResponse
} from '../../_lib/intelligence.js';
import { verifyAuth } from '../../_lib/auth.js';

const supabaseUrl = process.env.SUPABASE_URL || process.env.VITE_SUPABASE_URL || '';
const supabaseKey = (process.env.SUPABASE_SERVICE_ROLE_KEY || process.env.SUPABASE_WORKER_KEY || '') as string;

const workerTarget = process.env.VERCEL ? 'vps' : 'local';
const supabase = createClient(supabaseUrl, supabaseKey);

function logSupabaseFailure(requestId: string, operation: string, error: unknown): void {
    const candidate = error && typeof error === 'object' ? error as Record<string, unknown> : {};
    console.error(JSON.stringify({
        requestId,
        operation,
        code: typeof candidate.code === 'string' ? candidate.code : undefined,
        message: typeof candidate.message === 'string' ? candidate.message : undefined,
        details: typeof candidate.details === 'string' ? candidate.details : undefined,
        hint: typeof candidate.hint === 'string' ? candidate.hint : undefined,
        status: typeof candidate.status === 'number' ? candidate.status : undefined
    }));
}

const generateUuid = () => {
    return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function(c) {
        const r = Math.random() * 16 | 0, v = c === 'x' ? r : (r & 0x3 | 0x8);
        return v.toString(16);
    });
};

// ============================================================================
// PRICE CLASSIFICATION HELPERS
// ============================================================================

/**
 * Checks if a value is a valid price input (not null/undefined/empty/whitespace/NaN/Infinity/negative).
 * Returns the original value if valid, otherwise returns null.
 * Does NOT coerce strings to numbers - raw validation only.
 */
function isValidPriceInput(value: unknown): value is number | string {
  if (value === null || value === undefined) return false;
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (trimmed === '') return false;
    // Allow numeric strings like "1000000", "0", "1.5"
    if (!/^-?\d+(\.\d+)?$/.test(trimmed)) return false;
    const num = Number(trimmed);
    if (!Number.isFinite(num)) return false;
    if (num < 0) return false;
    return true;
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return false;
    if (value < 0) return false;
    return true;
  }
  return false;
}

/**
 * Checks if a value is a valid discount input.
 * Similar to price but allows 0.
 */
function isValidDiscount(value: unknown): value is number | string {
  if (value === null || value === undefined) return false;
  if (typeof value === 'string') {
    const trimmed = value.trim();
    if (trimmed === '') return false;
    if (!/^-?\d+(\.\d+)?$/.test(trimmed)) return false;
    const num = Number(trimmed);
    if (!Number.isFinite(num)) return false;
    if (num < 0) return false;
    return true;
  }
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) return false;
    if (value < 0) return false;
    return true;
  }
  return false;
}

// ============================================================================
// PRICE CLASSIFIER - Accepts raw database values (unknown) before coercion
// ============================================================================

export type PriceStatus = 'priced' | 'unpriced' | 'preorder' | 'invalid_price_data';

export interface PriceClassification {
  status: PriceStatus;
  originalPrice: number;
  discount: number;
  finalPrice: number;
  isPriced: boolean;
  isPreorder: boolean;
  isValid: boolean;
}

/**
 * Classifies product final price from RAW database values.
 * Does NOT use Number() coercion before validation - handles raw types directly.
 *
 * @param price - Raw price from DB (could be number, string, null, undefined)
 * @param discount - Raw discount from DB (could be number, string, null, undefined)
 * @param explicitProductStatus - Optional explicit status from product schema (e.g., arrival_type)
 */
function classifyProductFinalPrice(
  price: unknown,
  discount: unknown,
  explicitProductStatus?: string
): PriceClassification {
  // ---- Validate price ----
  let validatedPrice = 0;
  let priceValid = false;

  if (isValidPriceInput(price)) {
    validatedPrice = typeof price === 'string' ? Number(price.trim()) : price;
    priceValid = true;
  } else if (price === null || price === undefined || (typeof price === 'string' && price.trim() === '')) {
    // Missing/empty price - not an error, just unpriced
    validatedPrice = 0;
    priceValid = false;
  } else {
    // Invalid price data (negative, NaN, Infinity, non-numeric string)
    return {
      status: 'invalid_price_data',
      originalPrice: 0,
      discount: 0,
      finalPrice: 0,
      isPriced: false,
      isPreorder: false,
      isValid: false
    };
  }

  // ---- Validate discount ----
  let validatedDiscount = 0;

  if (isValidDiscount(discount)) {
    validatedDiscount = typeof discount === 'string' ? Number(discount.trim()) : discount;
  } else if (discount === null || discount === undefined || (typeof discount === 'string' && discount.trim() === '')) {
    validatedDiscount = 0;
  } else {
    // Invalid discount (negative, NaN, Infinity, non-numeric string)
    return {
      status: 'invalid_price_data',
      originalPrice: priceValid ? validatedPrice : 0,
      discount: 0,
      finalPrice: 0,
      isPriced: false,
      isPreorder: false,
      isValid: false
    };
  }

  // ---- Calculate final price ----
  let finalPrice = validatedPrice - validatedDiscount;

  // Discount cannot exceed price
  if (finalPrice < 0) {
    return {
      status: 'invalid_price_data',
      originalPrice: validatedPrice,
      discount: validatedDiscount,
      finalPrice: 0,
      isPriced: false,
      isPreorder: false,
      isValid: false
    };
  }

  // ---- Determine status ----
  const isZeroPrice = finalPrice === 0 && validatedPrice === 0;
  let status: PriceStatus;
  let isPreorder = false;

  // Preorder only if explicit catalog status proves it (e.g., arrival_type)
  if (explicitProductStatus) {
    const normalized = String(explicitProductStatus).toLowerCase().trim();
    if (normalized === 'preorder' || normalized === 'pre-order' || normalized === 'custom') {
      isPreorder = true;
    }
  }

  if (isZeroPrice) {
    // Zero price without explicit preorder status = unpriced (custom/quote)
    status = isPreorder ? 'preorder' : 'unpriced';
  } else if (priceValid && validatedPrice > 0) {
    status = 'priced';
  } else {
    status = 'unpriced';
  }

  return {
    status,
    originalPrice: validatedPrice,
    discount: validatedDiscount,
    finalPrice,
    isPriced: status === 'priced',
    isPreorder,
    isValid: true
  };
}


function parseAndNormalizeDesignState(aiResponseText: string, incomingDesignState: any) {
  if (!aiResponseText.includes('```json_design_state')) {
    return { cleanText: aiResponseText, designState: incomingDesignState };
  }

  try {
    const parts = aiResponseText.split('```json_design_state');
    if (parts.length > 1) {
      const jsonStr = parts[1].split('```')[0].trim();
      const parsed = JSON.parse(jsonStr);

      const parsedCategory =
        parsed && typeof parsed === 'object' && !Array.isArray(parsed)
          ? (parsed.category || parsed.type)
          : null;

      if (parsedCategory) {
        parsed.category = parsedCategory;
        delete parsed.type;
        let rawCat = String(parsed.category || '').toLowerCase();
        if (rawCat.includes('meja makan') || rawCat.includes('dining')) parsed.category = 'dining_table';
        else if (rawCat.includes('lemari') || rawCat.includes('wardrobe')) parsed.category = 'wardrobe';
        else if (rawCat.includes('sofa')) parsed.category = 'sofa';
        else if (rawCat.includes('tv') || rawCat.includes('credenza')) parsed.category = 'tv_cabinet';
        else if (rawCat.includes('kitchen')) parsed.category = 'kitchen_set';
        else if (rawCat.includes('kursi') || rawCat.includes('chair')) parsed.category = 'chair';
        else if (rawCat.includes('meja') || rawCat.includes('table')) parsed.category = 'table';
        else parsed.category = 'other';

        if (parsed.capacity !== undefined && parsed.capacity !== null) {
          const match = String(parsed.capacity).match(/\d+/);
          if (match) parsed.capacity = parseInt(match[0], 10);
        }

        let dims = parsed.dimensions;
        if (!dims || typeof dims !== 'object') dims = {};

        if (parsed.width && !dims.length) dims.length = isNaN(Number(parsed.width)) ? parsed.width : Number(parsed.width);
        if (parsed.depth && !dims.width) dims.width = isNaN(Number(parsed.depth)) ? parsed.depth : Number(parsed.depth);
        if (parsed.height && !dims.height) dims.height = isNaN(Number(parsed.height)) ? parsed.height : Number(parsed.height);
        if (!dims.unit) dims.unit = 'cm';

        parsed.dimensions = dims;
        delete parsed.width;
        delete parsed.depth;
        delete parsed.height;

        if (incomingDesignState && typeof incomingDesignState === 'object') {
          const prevVer = incomingDesignState.version || 1;
          parsed.version = prevVer + 1;
          const prevVis = incomingDesignState.visualization || {};
          const newVis = parsed.visualization || {};

          if (prevVis.status === 'ready') {
            newVis.status = 'stale';
            newVis.imageUrl = prevVis.imageUrl;
            newVis.designVersion = prevVis.designVersion || prevVer;
            const hist = prevVis.visualizationHistory || [];
            if (prevVis.imageUrl && !hist.some((h: any) => h.imageUrl === prevVis.imageUrl)) {
              hist.push({
                designVersion: prevVis.designVersion || prevVer,
                imageUrl: prevVis.imageUrl,
                generatedAt: prevVis.generatedAt
              });
            }
            newVis.visualizationHistory = hist;
          } else if (!newVis.status) {
            newVis.status = 'not_configured';
            newVis.designVersion = parsed.version;
            newVis.visualizationHistory = prevVis.visualizationHistory || [];
          }
          parsed.visualization = newVis;
        } else if (!parsed.version) {
          parsed.version = 1;
          if (!parsed.visualization) {
            parsed.visualization = { status: 'not_configured', designVersion: 1 };
          }
        }

        return { cleanText: aiResponseText, designState: parsed };
      }
    }
  } catch (err) {
    console.warn('Failed parsing json_design_state in chat.ts:', err);
  }
  return { cleanText: aiResponseText, designState: incomingDesignState };
}

async function fetchCatalogContext(
  userMessage: string,
  sessionContext?: ConversationContext
): Promise<{
  catalogPrompt: string;
  topMatchedProduct: any | null;
  filterResult: FilterResult;
  intent: UserIntent;
  context: ConversationContext;
}> {
  const intent = classifyUserIntent(userMessage, sessionContext);
  const context = mergeConversationContext(sessionContext, userMessage, intent);

  try {
    const catalogPageSize = 500;
    let catalogOffset = 0;
    const data: any[] = [];

    while (true) {
      const { data: page, error } = await supabase
        .from('products')
        .select('id,name,category,subcategory,description,price,discount,stock,unit,image_url,images,arrival_type,created_at')
        .order('created_at', { ascending: false })
        .order('id', { ascending: true })
        .range(catalogOffset, catalogOffset + catalogPageSize - 1);

      if (error) throw error;
      if (!page || page.length === 0) break;

      data.push(...page);
      catalogOffset += page.length;
    }

    if (data.length === 0) {
      console.warn('Catalog retrieval warning: empty result');
      const emptyResult: FilterResult = {
        matchedProducts: [],
        filteredOutCount: 0,
        reasoning: 'Katalog kosong atau koneksi Supabase bermasalah',
        isBudgetConstrained: false,
        closestAlternatives: [],
        unmetConstraint: 'none'
      };
      return {
        catalogPrompt: '[KATALOG SUPABASE]\nKatalog tidak tersedia sementara. Jawab berdasarkan panduan resmi AGM.\n[/KATALOG SUPABASE]',
        topMatchedProduct: null,
        filterResult: emptyResult,
        intent,
        context
      };
    }

    const allProducts: CatalogProduct[] = data.map((p: any) => {
      const priceClassification = classifyProductFinalPrice(p.price, p.discount, p.arrival_type);
      return {
        id: p.id,
        name: p.name || '',
        category: p.category || '',
        subcategory: p.subcategory || '',
        description: p.description || '',
        price: priceClassification.originalPrice,
        discount: priceClassification.discount,
        final_price: priceClassification,
        stock: Number(p.stock) || 0,
        unit: p.unit || 'Pcs',
        arrival_type: p.arrival_type || '',
        image_url: p.image_url || (Array.isArray(p.images) && p.images[0]) || '',
        images: Array.isArray(p.images) ? p.images : []
      };
    });

    const filterResult = filterAndRankCatalogProducts(allProducts, context.constraints);
    const topMatched = filterResult.matchedProducts[0] || filterResult.closestAlternatives[0] || null;

    // Build real-time subcategory overview
    const subcatMap: Record<string, { count: number; minPrice: number; maxPrice: number; sample: string[] }> = {};
    for (const p of allProducts) {
      const sc = p.subcategory || p.category || 'Lainnya';
      const finalPriceInfo = p.final_price as PriceClassification;
      const effPrice = finalPriceInfo.isPriced && finalPriceInfo.finalPrice > 0 ? finalPriceInfo.finalPrice : 0;
      if (!subcatMap[sc]) {
        subcatMap[sc] = { count: 0, minPrice: effPrice || 999999999, maxPrice: effPrice, sample: [] };
      }
      subcatMap[sc].count += 1;
      if (effPrice > 0) {
        if (effPrice < subcatMap[sc].minPrice) subcatMap[sc].minPrice = effPrice;
        if (effPrice > subcatMap[sc].maxPrice) subcatMap[sc].maxPrice = effPrice;
      }
      if (p.name && subcatMap[sc].sample.length < 3 && p.name !== '-') {
        subcatMap[sc].sample.push(p.name);
      }
    }

    const taxonomySummary = Object.entries(subcatMap).map(([catName, info]) => {
      const minText = info.minPrice < 999999999 ? `Rp ${info.minPrice.toLocaleString('id-ID')}` : 'Rp 0 (Custom)';
      const maxText = info.maxPrice > 0 ? `Rp ${info.maxPrice.toLocaleString('id-ID')}` : 'Rp 0';
      return `- ${catName} (${info.count} produk, ${minText} - ${maxText}): Contoh: ${info.sample.join(', ')}`;
    }).join('\n');

    const candidateProducts = filterResult.matchedProducts.length > 0
      ? filterResult.matchedProducts.slice(0, 10)
      : filterResult.closestAlternatives.slice(0, 10);

    const compactProducts = candidateProducts.map(p => {
      const fc = p.final_price as PriceClassification;
      return {
        id: p.id,
        name: p.name,
        subcategory: p.subcategory || p.category,
        description: p.description,
        price: p.price,
        discount: p.discount,
        final_price: fc,
        stock: p.stock,
        availability: fc.isPreorder ? 'Pre-order (konfirmasi harga)' : (p.stock || 0) > 0 ? `Ready (${p.stock} ${p.unit})` : (fc.isPriced ? 'Custom' : 'Hubungi toko'),
        unit: p.unit || 'Pcs',
        image_url: p.image_url
      };
    });

    let integrityRule = '';
    if (context.constraints.maxPrice) {
      // Filter by budget programmatically using classifier status
      const budgetMatched = filterResult.matchedProducts.filter(p => {
        const fc = p.final_price as PriceClassification;
        return fc.isPriced && fc.finalPrice <= context.constraints.maxPrice!;
      });
      if (budgetMatched.length === 0) {
        integrityRule = `\n[PERINGATAN INTEGRITAS ANGGARAN]: Customer mencari produk dengan budget maksimal Rp ${context.constraints.maxPrice.toLocaleString('id-ID')}. TIDAK ADA produk katalog ready stock di bawah harga ini. Anda DILARANG mengarang produk atau mengubah harga. Jelaskan bahwa produk katalog ready stock mulai dari harga terendah di atas, dan tawarkan pembuatan custom ukuran di bengkel Toko AGM 2 Ketapang agar mendekati budget customer.\n`;
      } else {
        integrityRule = `\n[PANDUAN ANGGARAN]: Customer memiliki budget maksimal Rp ${context.constraints.maxPrice.toLocaleString('id-ID')}. Hanya rekomendasikan produk di atas yang harganya SESUAI budget (final_price <= Rp ${context.constraints.maxPrice.toLocaleString('id-ID')}).\n`;
      }
    }

    const catalogPrompt = `[RINGKASAN SELURUH SUBKATEGORI KATALOG TOKO AGM KETAPANG]\n${taxonomySummary}\n[/RINGKASAN SELURUH SUBKATEGORI]

[PRODUK KATALOG TERPILIH - DATA REAL-TIME SUPABASE]
${JSON.stringify(compactProducts, null, 2)}
${integrityRule}
[ATURAN PENTING PENGGUNAAN KATALOG]:
- Gunakan data di atas untuk menjawab customer secara akurat mengenai stok, harga, variasi, dan detail gambar produk.
- JANGAN PERNAH mengarang stok atau harga yang berbeda dari data Supabase di atas.
- Jika merekomendasikan produk, cantumkan blok \`\`\`json_product_recommendations di akhir jawaban dengan id, name, price, discount, final_price, stock, unit, dan image_url asli dari data.
[/PRODUK KATALOG TERPILIH]`;

    return {
      catalogPrompt,
      topMatchedProduct: topMatched,
      filterResult,
      intent,
      context
    };
  } catch (error: any) {
    console.warn('Catalog retrieval exception:', error?.message || error);
    const fallbackResult: FilterResult = {
      matchedProducts: [],
      filteredOutCount: 0,
      reasoning: 'Gagal membaca katalog',
      isBudgetConstrained: false,
      closestAlternatives: [],
      unmetConstraint: 'none'
    };
    return {
      catalogPrompt: '[KATALOG SUPABASE]\nKatalog sementara tidak tersedia. Gunakan panduan resmi AGM.\n[/KATALOG SUPABASE]',
      topMatchedProduct: null,
      filterResult: fallbackResult,
      intent,
      context
    };
  }
}

export default async function handler(req: VercelRequest, res: VercelResponse) {
    const requestId = typeof req.query?.request_id === 'string' ? req.query.request_id : 'unknown';
    console.info(`[AGM TRACE] ${new Date().toISOString()} stage=chat-entry id=${requestId} method=${req.method} path=/api/ai/chat`);
    res.setHeader('Access-Control-Allow-Origin', '*');
    res.setHeader('Access-Control-Allow-Methods', 'POST, OPTIONS');
    res.setHeader('Access-Control-Allow-Headers', 'Content-Type, Authorization');

    if (req.method === 'OPTIONS') {
        return res.status(200).json({ ok: true });
    }

    if (req.method !== 'POST') {
        return res.status(405).json({ success: false, message: 'Method Not Allowed' });
    }

    const { message, conversationId, attachment, currentDesignState, history: clientHistory } = req.body || {};
    const auth = await verifyAuth(req);
    const userId = auth.isAuthenticated ? auth.userId : null;

    if (!message || typeof message !== 'string') {
        console.info(`[AGM TRACE] ${new Date().toISOString()} stage=chat-exit id=${requestId} status=400`);
        return res.status(400).json({ success: false, message: 'Missing or invalid message in request body.' });
    }

    try {
        const validConversationId = (conversationId && typeof conversationId === 'string' && conversationId.length === 36)
            ? conversationId
            : generateUuid();

        let messagePayload: string = message;
        if ((attachment && typeof attachment === 'object' && attachment.storage_url) || currentDesignState) {
            messagePayload = JSON.stringify({
                text: message,
                currentDesignState: currentDesignState || null,
                attachment: (attachment && typeof attachment === 'object' && attachment.storage_url) ? {
                    id: attachment.id || generateUuid(),
                    filename: attachment.filename || 'file',
                    mime_type: attachment.mime_type || 'application/octet-stream',
                    size: attachment.size || 0,
                    storage_url: attachment.storage_url,
                    source: attachment.source || 'furniture_reference'
                } : undefined
            });
        }

        // Generate a temporary guest-safe capability token.
        // Only its SHA-256 hash is persisted in the database.
        const accessToken = randomBytes(32).toString('base64url');
        const accessTokenHash = createHash('sha256')
            .update(accessToken)
            .digest('hex');

        // 1. Insert initial job record into Supabase
        const { data, error } = await supabase.from('ai_jobs').insert({
            conversation_id: validConversationId,
            user_id: userId,
            access_token_hash: accessTokenHash,
            message: messagePayload,
            status: 'pending',
            created_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
            worker_target: workerTarget
        }).select();

        if (error) {
            logSupabaseFailure(requestId, 'ai_jobs.insert', error);
            return res.status(500).json({ success: false, message: 'Failed to create AI job.' });
        }

        if (!data || data.length === 0) {
            return res.status(500).json({ success: false, message: 'Failed to retrieve inserted AI job data.' });
        }

        const insertedJobId = data[0].id;

        // Reconstruct conversation history (from client payload or Supabase ai_jobs)
        let conversationHistory: ConversationTurn[] = Array.isArray(clientHistory) ? clientHistory : [];
        if (userId && conversationHistory.length === 0 && validConversationId) {
            try {
                let historyQuery = supabase
                    .from('ai_jobs')
                    .select('message, response, created_at')
                    .eq('conversation_id', validConversationId)
                    .eq('status', 'completed')
                    .order('created_at', { ascending: false })
                    .limit(4);

                if (userId) {
                    historyQuery = historyQuery.eq('user_id', userId);
                }

                const { data: pastJobs } = await historyQuery;
                if (pastJobs && pastJobs.length > 0) {
                    const chronological = [...pastJobs].reverse();
                    for (const pj of chronological) {
                        let userText = pj.message;
                        try {
                            if (userText && userText.startsWith('{')) {
                                const parsed = JSON.parse(userText);
                                if (parsed.text) userText = parsed.text;
                            }
                        } catch {}
                        if (userText && typeof userText === 'string') conversationHistory.push({ role: 'user', content: userText });
                        if (pj.response && typeof pj.response === 'string') conversationHistory.push({ role: 'assistant', content: pj.response });
                    }
                }
            } catch (histErr) {
                console.warn('Failed to fetch historical session context:', histErr);
            }
        }

        // Fold past turns into session context
        let priorContext: ConversationContext | undefined = undefined;
        for (const turn of conversationHistory) {
            if (turn.role === 'user') {
                const tIntent = classifyUserIntent(turn.content, priorContext);
                priorContext = mergeConversationContext(priorContext, turn.content, tIntent);
            }
        }

        // 2. Prepare Context Prompt for Cloud AI Execution
        const { topMatchedProduct, filterResult, intent, context: activeContext } = await fetchCatalogContext(message, priorContext);

        // Detect relevant image URL (user attachment, active visualization, or top catalog product image)
        let targetImageUrl: string | null = null;
        if (attachment && typeof attachment === 'object' && attachment.storage_url) {
            const mime = (attachment.mime_type || '').toLowerCase();
            const fname = (attachment.filename || '').toLowerCase();
            if (mime.startsWith('image/') || fname.endsWith('.jpg') || fname.endsWith('.jpeg') || fname.endsWith('.png') || fname.endsWith('.webp')) {
                targetImageUrl = attachment.storage_url;
            }
        }
        if (!targetImageUrl && currentDesignState?.visualization?.imageUrl) {
            const msgLower = message.toLowerCase();
            if (msgLower.includes('visual') || msgLower.includes('gambar') || msgLower.includes('desain ini') || msgLower.includes('warna') || msgLower.includes('proporsi')) {
                targetImageUrl = currentDesignState.visualization.imageUrl;
            }
        }
        if (!targetImageUrl && topMatchedProduct?.image_url) {
            const msgLower = message.toLowerCase();
            const hasVisualOrDimensionCue = [
                'gambar', 'foto', 'lihat', 'tampak', 'ukuran', 'dimensi', 'panjang',
                'lebar', 'tinggi', 'stiker', 'muat', 'cm', 'meter', 'detail', 'bentuk',
                'pintu', 'sekat', 'rak', 'kaca', 'acp', 'kompor', 'wastafel'
            ].some(w => msgLower.includes(w));
            if (hasVisualOrDimensionCue) {
                targetImageUrl = topMatchedProduct.image_url;
            }
        }

        // Deterministic grounding gate: whenever the turn carries a hard constraint or a
        // policy/stock question, answer straight from Supabase rows instead of an LLM.
        // ponytail: full deterministic bypass for constrained turns; drop the gate if a
        // future provider is proven not to alter prices/stock.
        // Deterministic grounding gate: only bypass LLM for purely static, non-conversational
        // policy/location/hours queries or explicitly out-of-scope requests.
        // ponytail: Keep fast-path strictly for deterministic factual lookup; all product
        // recommendation, comparison, exploration, and custom inquiries must use the AI pipeline.
        const staticDeterministicIntents: UserIntent[] = [
            'showroom_info', 'operating_hours', 'shipping_policy',
            'contact_info', 'out_of_scope', 'clarification'
        ];

        // Explanatory lead-ins such as 'jelaskan' and 'ingin tahu' must not block deterministic factual business answers.
        const isConversationalOrExploratory = /rekomendasi|pilihan|beda|perbedaan|bagus mana|mana yang cocok|saran|model apa saja|apa saja model|buatkan|custom|cari/i.test(message);

        if (staticDeterministicIntents.indexOf(intent) !== -1 && !isConversationalOrExploratory) {
            const groundedText = generateGroundedResponse(
                intent,
                filterResult,
                activeContext.constraints,
                activeContext
            );
            const groundedDesignState = parseAndNormalizeDesignState(groundedText, currentDesignState).designState;

            const { error: groundedUpdateError } = await supabase
                .from('ai_jobs')
                .update({
                    status: 'completed',
                    response: groundedText,
                    completed_at: new Date().toISOString()
                })
                .eq('id', insertedJobId);

            if (groundedUpdateError) {
                console.error('Supabase ai_jobs grounded update failed:', groundedUpdateError);
            }

            console.log(`[AI ROUTING] Fast-path deterministic bypass for intent '${intent}' (job ${insertedJobId})`);

            return res.status(200).json({
                success: true,
                job_id: insertedJobId,
                access_token: accessToken,
                conversation_id: validConversationId,
                status: 'completed',
                response: groundedText,
                design_state: groundedDesignState || null
            });
        }

        console.log(`[AI ROUTING] Queue-first worker dispatch for intent '${intent}' (job ${insertedJobId})`);

                // 3. Queue-first: return pending immediately. Worker claims job via claim_ai_job() RPC.
        return res.status(200).json({
            success: true,
            job_id: insertedJobId,
            access_token: accessToken,
            conversation_id: validConversationId,
            status: 'pending',
            response: null,
            design_state: null
        });

    } catch (error: any) {
        console.error(JSON.stringify({ requestId, operation: 'ai_jobs.handler', category: 'unhandled_exception' }));
        return res.status(500).json({ success: false, message: 'Internal server error.' });
    }
}
