import React, { useState, useEffect, useRef, useCallback } from 'react';
import { supabase } from '../supabaseClient';
import { formatFileSize } from '../config/fileConfig';
import type { FurnitureDesignState } from '../types/furniture';
import { DesignSummaryCard } from './DesignSummaryCard';
import { AGMAssistantMark } from './AGMAssistantMark';
import { AIRichText } from './AIRichText';
import { AIProductCard, type AIProductRecommendation } from './AIProductCard';

interface AttachmentInfo {
  id?: string;
  filename: string;
  mime_type: string;
  size: number;
  storage_url?: string;
}

interface Message {
  id: string;
  sender: 'user' | 'ai';
  text: string;
  timestamp: string;
  attachment?: AttachmentInfo;
  designState?: FurnitureDesignState;
  productRecommendations?: AIProductRecommendation[];
  isEdited?: boolean;
}

const generateUuid = () => {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, function(c) {
    const r = Math.random() * 16 | 0, v = c === 'x' ? r : (r & 0x3 | 0x8);
    return v.toString(16);
  });
};

const getFileBadge = (filename: string): string => {
  const lower = filename.toLowerCase();
  if (lower.endsWith('.pdf')) return 'PDF';
  if (lower.endsWith('.docx')) return 'DOC';
  if (lower.endsWith('.csv')) return 'CSV';
  if (lower.endsWith('.xlsx')) return 'XLS';
  if (lower.endsWith('.jpg') || lower.endsWith('.jpeg')) return 'JPG';
  if (lower.endsWith('.png')) return 'PNG';
  if (lower.endsWith('.webp')) return 'WEBP';
  return 'FILE';
};

const PRODUCT_RECOMMENDATION_BLOCK_REGEX = /```\s*json_product_recommendations\s*\n?([\s\S]*?)\s*```/i;
const PRODUCT_CATALOG_BLOCK_REGEX = /```\s*json_product_catalog\s*\n?([\s\S]*?)\s*```/i;
const PRODUCT_BLOCK_REGEX = /```\s*(?:json_product_recommendations|json_product_catalog)\s*\n?([\s\S]*?)\s*```/i;

// Payload produk adalah data internal. Bersihkan marker tanpa pagar dan
// blok yang pagar penutupnya hilang agar JSON tidak muncul di chat.
const PRODUCT_BLOCK_FALLBACK_REGEX =
  /(?:^|\n)[ \t]*`{0,3}[ \t]*json_product_(?:recommendations|catalog)\b[^\r\n]*(?:\r?\n|$)[\s\S]*$/i;

const stripProductPayloads = (text: string): string =>
  text
    .replace(PRODUCT_BLOCK_REGEX, '')
    .replace(PRODUCT_BLOCK_FALLBACK_REGEX, '');

// Rapikan teks balasan AI: normalisasi baris & spasi, format dipertahankan untuk AIRichText
const sanitizeAiText = (text: string): string =>
  stripProductPayloads(text)
    .replace(/\r\n/g, '\n')
    .replace(/[ \t]+$/gm, '')
    .replace(/^[ \t]+/gm, '')
    .replace(/\n{3,}/g, '\n\n')
    .trim();

// Ambil rekomendasi produk terstruktur dari balasan AI (hanya field katalog nyata)
const parseProductRecommendations = (rawText: string): AIProductRecommendation[] => {
  const catalogMatch = rawText.match(PRODUCT_CATALOG_BLOCK_REGEX);
  const match = catalogMatch || rawText.match(PRODUCT_RECOMMENDATION_BLOCK_REGEX);
  if (!match) return [];

  try {
    const parsed = JSON.parse(match[1]);
    if (!Array.isArray(parsed)) return [];

    const validProducts = parsed.filter(
      (item: any) => item && typeof item.name === 'string' && item.name.trim()
    );

    // Katalog tampil seluruhnya; rekomendasi dibatasi maksimal lima kartu.
    const displayedProducts = catalogMatch
      ? validProducts
      : validProducts.slice(0, 5);

    return displayedProducts.map((item: any) => ({
      id: typeof item.id === 'string' ? item.id : undefined,
      name: String(item.name).trim(),
      subcategory: item.subcategory ? String(item.subcategory) : undefined,
      price: Number(item.price) || undefined,
      discount: Number(item.discount) || undefined,
      final_price: (typeof item.final_price === 'object' && item.final_price !== null)
        ? Number((item.final_price as any).finalPrice) || undefined
        : Number(item.final_price) || undefined,
      stock: Number(item.stock) || 0,
      unit: item.unit ? String(item.unit) : undefined,
      image_url: typeof item.image_url === 'string' && item.image_url.trim()
        ? item.image_url.trim()
        : undefined,
    }));
  } catch (err) {
    console.warn('Failed parsing AGM product block:', err);
    return [];
  }
};

const parseDesignStateFromAiText = (rawText: string, previousDesignState?: FurnitureDesignState | null): { cleanText: string; designState?: FurnitureDesignState; productRecommendations?: AIProductRecommendation[] } => {
  const productRecommendations = parseProductRecommendations(rawText);
  const withoutProducts = stripProductPayloads(rawText);
  const fencedJsonBlockRegex = /```json_design_state\s*([\s\S]*?)\s*```/;
  const plainJsonBlockRegex = /(?:^|\n)[ \t]*json_design_state[ \t]*\r?\n([\s\S]*)$/;
  const match =
    withoutProducts.match(fencedJsonBlockRegex) ||
    withoutProducts.match(plainJsonBlockRegex);

  if (!match) {
    return {
      cleanText: sanitizeAiText(withoutProducts),
      productRecommendations: productRecommendations.length ? productRecommendations : undefined
    };
  }

  try {
    const parsedObj = JSON.parse(match[1]);

    if (!parsedObj || typeof parsedObj !== 'object' || Array.isArray(parsedObj)) {
      throw new Error('json_design_state must contain an object');
    }
    const parsedDimensions =
      parsedObj.dimensions && typeof parsedObj.dimensions === 'object' && !Array.isArray(parsedObj.dimensions)
        ? parsedObj.dimensions
        : {};
    const parsedMaterialEntries =
      parsedObj.material &&
      typeof parsedObj.material === 'object' &&
      !Array.isArray(parsedObj.material)
        ? Object.entries(parsedObj.material).filter(
            ([key, value]) =>
              !!key.trim() && typeof value === 'string' && !!value.trim()
          ).map(([key, value]) => [key.trim(), (value as string).trim()])
        : [];

    const parsedMaterial =
      typeof parsedObj.material === 'string'
        ? parsedObj.material.trim() || undefined
        : parsedMaterialEntries.length > 0
          ? Object.fromEntries(parsedMaterialEntries)
          : undefined;

    const normalizeDimension = (value: unknown): number | undefined => {
      if (value === null || value === undefined || value === '') return undefined;
      const number = Number(value);
      return Number.isFinite(number) && number >= 0 ? number : undefined;
    };
const cleanText = sanitizeAiText(
      withoutProducts
        .replace(fencedJsonBlockRegex, '')
        .replace(plainJsonBlockRegex, '')
    );

    return {
      cleanText: cleanText || 'Berikut adalah draf spesifikasi furniture sesuai kebutuhan Anda:',
      productRecommendations: productRecommendations.length ? productRecommendations : undefined,
      designState: {
        version: Number.isFinite(Number(parsedObj.version)) && Number(parsedObj.version) > 0
          ? Math.floor(Number(parsedObj.version))
          : previousDesignState
            ? Math.max(1, Math.floor(Number(previousDesignState.version) || 1)) + 1
            : 1,

        category: (
          (parsedObj.category || parsedObj.type) &&
          String(parsedObj.category || parsedObj.type).toLowerCase() !== 'furniture'
        )
          ? (parsedObj.category || parsedObj.type)
          : previousDesignState?.category ||
            (/kitchen|dapur|kompor|sink/i.test(withoutProducts) ? 'kitchen_set' : 'other'),

        subcategory: parsedObj.subcategory ?? previousDesignState?.subcategory,
        style: parsedObj.style ?? previousDesignState?.style,
        shape: parsedObj.shape ?? previousDesignState?.shape,

        dimensions: {
          length: normalizeDimension(parsedDimensions.length ?? parsedObj.width)
            ?? previousDesignState?.dimensions?.length,
          width: normalizeDimension(parsedDimensions.width ?? parsedObj.depth)
            ?? previousDesignState?.dimensions?.width,
          depth: normalizeDimension(parsedDimensions.depth)
            ?? previousDesignState?.dimensions?.depth,
          height: normalizeDimension(parsedDimensions.height ?? parsedObj.height)
            ?? previousDesignState?.dimensions?.height,
          unit: parsedDimensions.unit === 'mm'
            ? 'mm'
            : parsedDimensions.unit === 'cm'
              ? 'cm'
              : previousDesignState?.dimensions?.unit || 'cm'
        },

        material: parsedMaterial ?? previousDesignState?.material,
        color: parsedObj.color ?? previousDesignState?.color,
        finish: parsedObj.finish ?? previousDesignState?.finish,
        capacity: parsedObj.capacity ?? previousDesignState?.capacity,
        leg: parsedObj.leg ?? previousDesignState?.leg,
        sections: parsedObj.sections ?? previousDesignState?.sections,
        requirements: Array.isArray(parsedObj.requirements)
          ? parsedObj.requirements
          : previousDesignState?.requirements,
        notes: parsedObj.notes ?? previousDesignState?.notes,
        status: parsedObj.status || previousDesignState?.status || 'draft',

        visualization:
          parsedObj.visualization &&
          typeof parsedObj.visualization === 'object' &&
          !Array.isArray(parsedObj.visualization)
            ? {
                ...(previousDesignState?.visualization || {}),
                ...parsedObj.visualization
              }
            : previousDesignState?.visualization || { status: 'not_configured' }
      }
    };
  } catch (err) {
    console.warn('Failed parsing json_design_state block from AI:', err);
    return {
      cleanText: sanitizeAiText(withoutProducts),
      productRecommendations: productRecommendations.length ? productRecommendations : undefined
    };
  }
};


const AIChatWidget: React.FC<{ onOpenProduct?: (product: AIProductRecommendation) => void }> = ({ onOpenProduct }) => {
  const [isOpen, setIsOpen] = useState(false);
  const [message, setMessage] = useState('');
  const [copiedMessageId, setCopiedMessageId] = useState<string | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [history, setHistory] = useState<Message[]>(() => {
    try {
      const saved = localStorage.getItem('agm2_ai_chat_history');
      if (saved) {
        // Bersihkan sisa markdown pada riwayat lama
        return (JSON.parse(saved) as Message[]).map(m =>
          m.sender === 'ai' ? { ...m, text: sanitizeAiText(m.text) } : m
        );
      }
    } catch {}
    return [];
  });
  const [activeDesignState, setActiveDesignState] = useState<FurnitureDesignState | null>(() => {
    try {
      const saved = localStorage.getItem('agm2_ai_active_design');
      if (saved) return JSON.parse(saved);
    } catch {}
    return null;
  });
  const [isSubmittingCustomReq, setIsSubmittingCustomReq] = useState(false);
  const [isSubmittedCustomReq, setIsSubmittedCustomReq] = useState(false);

  const [isLoading, setIsLoading] = useState(false);
  const [loadingStatusText, setLoadingStatusText] = useState('Sedang memproses...');
  const [currentJobId, setCurrentJobId] = useState<string | null>(null);
  const [currentJobAccessToken, setCurrentJobAccessToken] = useState<string | null>(null);

  const [editingMessageId, setEditingMessageId] = useState<string | null>(null);
  const [editingText, setEditingText] = useState<string>('');

  const chatWindowRef = useRef<HTMLDivElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const pollAbortControllerRef = useRef<AbortController | null>(null);
  const conversationIdRef = useRef<string>(
    typeof window !== 'undefined' && localStorage.getItem('agm2_ai_conv_id')
      ? localStorage.getItem('agm2_ai_conv_id')!
      : generateUuid()
  );

  useEffect(() => {
    try {
      localStorage.setItem('agm2_ai_chat_history', JSON.stringify(history));
    } catch {}
  }, [history]);

  useEffect(() => {
    try {
      if (activeDesignState) {
        const serializedState = JSON.stringify(activeDesignState);
        localStorage.setItem('agm2_ai_active_design', serializedState);
        localStorage.setItem(
          'agm2_ai_last_design_state',
          JSON.stringify({
            state: activeDesignState,
            savedAt: new Date().toISOString()
          })
        );
      } else {
        // Chat baru mengosongkan state aktif, tetapi snapshot desain terakhir dipertahankan.
        localStorage.removeItem('agm2_ai_active_design');
      }
    } catch {}
  }, [activeDesignState]);

  const resolveDesignStateForPrompt = (prompt: string): FurnitureDesignState | null => {
    if (activeDesignState) return activeDesignState;

    const normalized = (prompt || '').toLocaleLowerCase('id-ID').replace(/\s+/g, ' ').trim();
    const hasChangeAction =
      /\b(?:ubah|mengubah|ganti|gantikan|revisi|perbarui|pertahankan|lanjutkan|sesuaikan|tambahkan|hapus|kurangi)\b/.test(normalized);
    const hasDesignField =
      /\b(?:warna|bentuk|dimensi|ukuran|panjang|lebar|tinggi|kedalaman|material|bahan|rangka|panel|acp|kaca|kompor|sink|kitchen set|furniture)\b/.test(normalized);
    const referencesPreviousDesign =
      /\b(?:sebelumnya|tadi|desain tersebut|draf tersebut|yang saya buat sebelumnya|yang sama|lanjutkan)\b/.test(normalized);

    if (!hasChangeAction || !hasDesignField || !referencesPreviousDesign) {
      return null;
    }

    try {
      const raw = localStorage.getItem('agm2_ai_last_design_state');
      if (!raw) return null;

      const stored = JSON.parse(raw);
      const candidate =
        stored?.state && typeof stored.state === 'object'
          ? stored.state
          : stored;

      if (
        candidate &&
        typeof candidate === 'object' &&
        !Array.isArray(candidate) &&
        (candidate.category || candidate.type)
      ) {
        console.info('[AGM Design] Restored previous design snapshot for a new conversation.');
        return candidate as FurnitureDesignState;
      }
    } catch (error) {
      console.warn('[AGM Design] Could not restore previous design snapshot:', error);
    }

    return null;
  };

  const handleJobCompleted = (status: string, responseText?: string, errorText?: string, source: 'Polling' | 'Direct' = 'Polling') => {
    console.log(`[AI ${source.toUpperCase()}] response received via ${source}. Status: ${status}`);
    setCurrentJobId(null);
    setCurrentJobAccessToken(null);
    setIsLoading(false);
    setLoadingStatusText('Sedang memproses...');

    if (status === 'completed' && responseText) {
      const { cleanText, designState, productRecommendations } = parseDesignStateFromAiText(responseText, activeDesignState);

      if (designState) {
        setActiveDesignState(designState);
      }

      setHistory(prev => prev.map(msg =>
        msg.text === 'AGM Assistant sedang memproses...'
          ? {
              id: msg.id || generateUuid(),
              sender: 'ai',
              text: cleanText,
              timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
              designState: designState,
              productRecommendations
            }
          : msg
      ));
    } else if (status === 'cancelled' || errorText === 'Proses dihentikan oleh pengguna.') {
      setHistory(prev => prev.map(msg =>
        msg.text === 'AGM Assistant sedang memproses...'
          ? { id: msg.id || generateUuid(), sender: 'ai', text: 'Proses dihentikan oleh pengguna.', timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) }
          : msg
      ));
    } else if (status === 'failed' && errorText) {
      const errorMessageText = `Terjadi kesalahan: ${errorText}`;
      setHistory(prev => prev.map(msg =>
        msg.text === 'AGM Assistant sedang memproses...'
          ? { id: msg.id || generateUuid(), sender: 'ai', text: errorMessageText, timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) }
          : msg
      ));
    }
  };
  const handleStopGeneration = useCallback(async () => {
    if (pollAbortControllerRef.current) {
      pollAbortControllerRef.current.abort();
      pollAbortControllerRef.current = null;
    }

    const targetJobId = currentJobId;
    const targetToken = currentJobAccessToken;

    setIsLoading(false);
    setLoadingStatusText('Sedang memproses...');
    setCurrentJobId(null);
    setCurrentJobAccessToken(null);

    setHistory(prev => prev.map(m =>
      m.text === 'AGM Assistant sedang memproses...'
        ? {
            ...m,
            text: 'Proses dihentikan oleh pengguna.',
            timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
          }
        : m
    ));

    if (targetJobId && targetToken) {
      try {
        await fetch('/api/ai/cancel-job', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            job_id: targetJobId,
            access_token: targetToken
          }),
          keepalive: true
        });
        console.log(`[AI CANCEL] Job ${targetJobId} cancellation dispatched.`);
      } catch (cancelErr) {
        console.warn(`[AI CANCEL] Job ${targetJobId} cancel request error:`, cancelErr);
      }
    }
  }, [currentJobId, currentJobAccessToken]);


  useEffect(() => {
    if (!isOpen || !isLoading || !currentJobId || !currentJobAccessToken) return;

    const targetJobId = currentJobId;
    const targetAccessToken = currentJobAccessToken;
    let isSubscribed = true;
    let timeoutId: ReturnType<typeof setTimeout> | undefined;
    let pollingDelay = 1500;
    const pollingStartedAt = Date.now();
    const maxPollingMs = 180000;

    const abortController = new AbortController();
    pollAbortControllerRef.current = abortController;
    console.log(`[AI POLLING] started securely for job ${targetJobId}`);

    const checkJob = async () => {
      if (!isSubscribed) return;
      const elapsed = Date.now() - pollingStartedAt;
      if (elapsed >= maxPollingMs) {
        handleJobCompleted('failed', undefined, 'Waktu tunggu respons AGM Assistant habis. Silakan coba lagi.', 'Polling');
        abortController.abort();
        return;
      }

      if (elapsed > 10000) {
        setLoadingStatusText('Menyiapkan rekomendasi produk...');
      } else if (elapsed > 3500) {
        setLoadingStatusText('Mengecek ketersediaan katalog AGM...');
      }

      try {
        const response = await fetch('/api/ai/job-status', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            job_id: targetJobId,
            access_token: targetAccessToken
          }),
          signal: abortController.signal
        });

        let data: any = {};
        try {
          data = await response.json();
        } catch {
          throw new Error(`Respons status tidak valid (HTTP ${response.status}).`);
        }

        if (!isSubscribed) return;

        if ([400, 401, 403, 404].includes(response.status)) {
          handleJobCompleted(
            'failed',
            undefined,
            data.message || 'Akses pemeriksaan job tidak valid atau telah kedaluwarsa.',
            'Polling'
          );
          return;
        }

        if (!response.ok || data.success !== true) {
          throw new Error(data.message || `HTTP ${response.status}`);
        }

        console.log(`[AI POLLING] status: ${data.status}`);

        if (data.status === 'cancelled') {
          handleJobCompleted('cancelled', undefined, 'Proses dihentikan oleh pengguna.', 'Polling');
          return;
        }

        if (data.status === 'completed' || data.status === 'failed') {
          handleJobCompleted(
            data.status,
            data.response,
            data.error || (data.status === 'failed' ? 'Permintaan tidak dapat diproses.' : undefined),
            'Polling'
          );
          return;
        }
        pollingDelay = Math.min(Math.round(pollingDelay * 1.35), 4000);
      } catch (err) {
        if (isSubscribed) {
          console.error(`[AI POLLING] error for job ${targetJobId}:`, err);
        }
      }

      if (isSubscribed) {
        timeoutId = setTimeout(checkJob, pollingDelay);
      }
    };

    void checkJob();

    return () => {
      isSubscribed = false;
      if (timeoutId !== undefined) clearTimeout(timeoutId);
      abortController.abort();
      if (pollAbortControllerRef.current === abortController) {
        pollAbortControllerRef.current = null;
      }
      console.log(`[AI POLLING] stopped/cleanup for job ${targetJobId}`);
    };
  }, [isOpen, isLoading, currentJobId, currentJobAccessToken]);

  useEffect(() => {
    if (chatWindowRef.current) {
      chatWindowRef.current.scrollTop = chatWindowRef.current.scrollHeight;
    }
  }, [history, isLoading, activeDesignState]);

  // Mobile chat uses a bounded floating panel.
  // The main page remains visible and keeps its normal scrolling behavior.




  const [customRequestRecord, setCustomRequestRecord] = useState<any | null>(null);
  const [activeCustomRequestId, setActiveCustomRequestId] = useState<string | null>(() => {
    try {
      return localStorage.getItem('agm2_active_custom_req_id');
    } catch {
      return null;
    }
  });
  const [activeCustomRequestToken, setActiveCustomRequestToken] = useState<string | null>(() => {
    try {
      return localStorage.getItem('agm2_active_custom_req_token');
    } catch {
      return null;
    }
  });

  const lastNotifiedStatusRef = React.useRef<Record<string, string>>({});
  const isPollingRef = React.useRef<boolean>(false);

  // Secure capability-token-based status polling for custom requests (Guest Safe)
  useEffect(() => {
    if (!isOpen || !activeCustomRequestId || !activeCustomRequestToken) return;

    let isMounted = true;
    let pollTimer: ReturnType<typeof setTimeout> | null = null;

    const processNotification = (newRecord: any) => {
      const reqId = newRecord.id;
      const newStatus = (newRecord.status || '').toLowerCase();
      const prevStatus = lastNotifiedStatusRef.current[reqId];

      if (prevStatus && prevStatus !== newStatus) {
        const refNum = newRecord.reference_number || `AGM-CUSTOM-${reqId.substring(0, 6).toUpperCase()}`;
        const priceStr = newRecord.quoted_price ? ` Rp ${Number(newRecord.quoted_price).toLocaleString('id-ID')}` : '';
        const adminMsg = newRecord.admin_response ? ` Catatan Admin: "${newRecord.admin_response}"` : '';
        let notifText = '';

        if (newStatus === 'reviewing') {
          notifText = `Pengajuan Anda (${refNum}) sedang direview oleh Admin AGM.`;
        } else if (newStatus === 'quoted') {
          notifText = `Penawaran harga untuk desain Anda (${refNum}) sudah tersedia:${priceStr}.${adminMsg}`;
        } else if (newStatus === 'approved') {
          notifText = `Penawaran desain Anda (${refNum}) telah disetujui oleh Admin AGM.`;
        } else if (newStatus === 'rejected') {
          notifText = `Pengajuan desain Anda (${refNum}) belum dapat dilanjutkan.${adminMsg}`;
        } else if (newStatus === 'completed') {
          notifText = `Pengajuan desain Anda (${refNum}) telah selesai diproses.`;
        }

        if (notifText) {
          setHistory(prev => [
            ...prev,
            {
              id: generateUuid(),
              sender: 'ai',
              text: notifText,
              timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
            }
          ]);
        }
      }

      lastNotifiedStatusRef.current[reqId] = newStatus;
    };

    const fetchStatusViaBackend = async (): Promise<string | null> => {
      if (isPollingRef.current) return null;
      isPollingRef.current = true;
      try {
        const res = await fetch('/api/customer/request-status', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            request_id: activeCustomRequestId,
            access_token: activeCustomRequestToken
          })
        });

        if (!isMounted) return null;

        if (res.status === 404) {
          // Token expired or invalid, stop polling
          return 'expired';
        }

        if (res.ok) {
          const resData = await res.json();
          if (resData.success && resData.request) {
            const req = resData.request;
            setCustomRequestRecord(req);
            processNotification(req);
            if (req.status && req.status !== 'draft') {
              setIsSubmittedCustomReq(true);
              setSubmittedRefNum(req.reference_number);
            }
            return (req.status || '').toLowerCase();
          }
        }
      } catch (err) {
        console.warn('Customer request status fetch error:', err);
      } finally {
        isPollingRef.current = false;
      }
      return null;
    };

    // Initial check on mount/open
    const runPollLoop = async () => {
      const status = await fetchStatusViaBackend();
      if (!isMounted) return;

      // Stop polling on terminal statuses or invalid tokens
      const terminalStatuses = ['completed', 'rejected', 'expired'];
      if (status && terminalStatuses.includes(status)) {
        return;
      }

      // Schedule next poll interval (12 seconds)
      pollTimer = setTimeout(runPollLoop, 12000);
    };

    runPollLoop();

    return () => {
      isMounted = false;
      if (pollTimer) clearTimeout(pollTimer);
    };
  }, [isOpen, activeCustomRequestId, activeCustomRequestToken]);



  const [attachmentSource, setAttachmentSource] = useState<'room_photo' | 'furniture_reference' | 'design_inspiration' | 'document'>('furniture_reference');
  const [showAttachmentMenu, setShowAttachmentMenu] = useState(false);

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>, source: 'room_photo' | 'furniture_reference' | 'design_inspiration' | 'document' = 'furniture_reference') => {
    const file = e.target.files?.[0];
    if (!file) return;

    const lower = file.name.toLowerCase();
    const isImg = ['.jpg', '.jpeg', '.png', '.webp'].some(ext => lower.endsWith(ext));
    const isDoc = ['.pdf', '.txt', '.docx', '.csv', '.xlsx'].some(ext => lower.endsWith(ext));

    if (!isImg && !isDoc) {
      alert('Format file tidak didukung. Gunakan JPG, PNG, WEBP, PDF, DOCX, TXT, CSV, atau XLSX.');
      if (fileInputRef.current) fileInputRef.current.value = '';
      return;
    }

    const maxBytes = isImg ? 10 * 1024 * 1024 : 20 * 1024 * 1024;
    if (file.size > maxBytes) {
      alert(`File terlalu besar. Maksimal ukuran ${isImg ? 'gambar' : 'dokumen'} ${isImg ? 10 : 20}MB.`);
      if (fileInputRef.current) fileInputRef.current.value = '';
      return;
    }

    setSelectedFile(file);
    setAttachmentSource(source);
    setShowAttachmentMenu(false);
  };

  const convertFileToBase64 = (file: File): Promise<string> => {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.readAsDataURL(file);
      reader.onload = () => resolve(reader.result as string);
      reader.onerror = error => reject(error);
    });
  };

  const startEditingMessage = (msg: Message) => {
    if (isLoading) {
      void handleStopGeneration();
    }
    setEditingMessageId(msg.id);
    setEditingText(msg.text);
  };

  const cancelEditingMessage = () => {
    setEditingMessageId(null);
    setEditingText('');
  };

  const saveAndResendMessage = async (msgId: string) => {
    const trimmed = editingText.trim();
    if (!trimmed) return;

    if (isLoading || currentJobId) {
      await handleStopGeneration();
    }

    const msgIndex = history.findIndex(m => m.id === msgId);
    if (msgIndex === -1) return;

    const editedUserMsg: Message = {
      ...history[msgIndex],
      text: trimmed,
      isEdited: true,
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    };

    const loadingAiMsg: Message = {
      id: generateUuid(),
      sender: 'ai',
      text: 'AGM Assistant sedang memproses...',
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    };

    const truncatedHistory = history.slice(0, msgIndex);
    truncatedHistory.push(editedUserMsg, loadingAiMsg);

    setHistory(truncatedHistory);
    setEditingMessageId(null);
    setEditingText('');
    setIsLoading(true);
    setLoadingStatusText('Menyiapkan rekomendasi...');

    try {
      const { data: authData } = await supabase.auth.getUser();
      const userId = authData?.user?.id || null;
      const { data: sessionData } = await supabase.auth.getSession();
      const accessToken = sessionData?.session?.access_token || null;

      const response = await fetch('/api/ai/chat', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(accessToken ? { 'Authorization': `Bearer ${accessToken}` } : {}),
        },
        body: JSON.stringify({
          message: trimmed,
          conversationId: conversationIdRef.current,
          userId: userId,
          attachment: editedUserMsg.attachment,
          currentDesignState: resolveDesignStateForPrompt(trimmed),
          history: history.slice(0, msgIndex)
            .filter(m => (m.sender === 'user' || m.sender === 'ai') && m.text !== 'AGM Assistant sedang memproses...')
            .slice(-6)
            .map(m => ({
              role: m.sender === 'user' ? 'user' : 'assistant',
              content: m.text
            }))
        }),
      });

      const responseText = await response.text();
      let data: any = {};
      try {
        data = responseText ? JSON.parse(responseText) : {};
      } catch {
        throw new Error(`Server response error (HTTP ${response.status})`);
      }

      if (!response.ok || data.success === false) {
        throw new Error(data.message || `Gagal mengirim permintaan.`);
      }

      if (
        typeof data.job_id !== 'string' ||
        typeof data.access_token !== 'string' ||
        !/^[A-Za-z0-9_-]{43}$/.test(data.access_token)
      ) {
        throw new Error('Respons job tidak memiliki kredensial akses yang valid.');
      }

      setCurrentJobAccessToken(data.access_token);
      setCurrentJobId(data.job_id);
      if (data.response) {
        handleJobCompleted('completed', data.response, undefined, 'Direct');
      }

    } catch (error: any) {
      if (error?.name === 'AbortError') {
        console.log('[AI RESEND] Request aborted by user.');
        return;
      }
      const errorMessageText = `Error: ${error.message}`;
      setHistory(prev => prev.map(msg =>
        msg.text === 'AGM Assistant sedang memproses...'
          ? { id: msg.id || generateUuid(), sender: 'ai', text: errorMessageText, timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) }
          : msg
      ));
      setIsLoading(false);
      setLoadingStatusText('Sedang memproses...');
      setCurrentJobId(null);
      setCurrentJobAccessToken(null);
      console.error('Error resending edited message:', error);
    }
  };

  const copyMessage = async (msg: Message) => {
    try {
      await navigator.clipboard.writeText(msg.text);
      setCopiedMessageId(msg.id);
      window.setTimeout(() => setCopiedMessageId(current => current === msg.id ? null : current), 1400);
    } catch {
      // Clipboard unavailable; keep chat usable.
    }
  };
  const sendMessage = async (textToSend?: string) => {
    const queryText = (textToSend || message).trim();
    if ((!queryText && !selectedFile) || isLoading) return;

    const userMessageText = queryText || (selectedFile ? `Tolong analisis file ${selectedFile.name}` : '');
    const activeFile = selectedFile;

    const userMessage: Message = {
      id: generateUuid(),
      sender: 'user',
      text: userMessageText,
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      attachment: activeFile ? {
        filename: activeFile.name,
        mime_type: activeFile.type || 'application/octet-stream',
        size: activeFile.size
      } : undefined
    };

    const loadingAiMsg: Message = {
      id: generateUuid(),
      sender: 'ai',
      text: 'AGM Assistant sedang memproses...',
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    };

    setHistory(prev => [...prev, userMessage, loadingAiMsg]);
    if (!textToSend) setMessage('');
    setSelectedFile(null);
    if (fileInputRef.current) fileInputRef.current.value = '';

    setIsLoading(true);
    setLoadingStatusText('Menyiapkan rekomendasi...');

    try {
      const { data: authData } = await supabase.auth.getUser();
      const userId = authData?.user?.id || null;
      const { data: sessionData } = await supabase.auth.getSession();
      const accessToken = sessionData?.session?.access_token || null;
      let uploadedAttachmentInfo: AttachmentInfo | undefined = undefined;

      if (activeFile) {
        setLoadingStatusText('Memproses file...');
        if (!accessToken) {
          let capabilityResponse = await fetch('/api/ai/guest-session/capability', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ conversationId: conversationIdRef.current })
          });
          if (capabilityResponse.status === 401) {
            const sessionResponse = await fetch('/api/ai/guest-session', {
              method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ conversationId: conversationIdRef.current })
            });
            if (!sessionResponse.ok) throw new Error('Sesi guest tidak tersedia.');
            capabilityResponse = await fetch('/api/ai/guest-session/capability', {
              method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ conversationId: conversationIdRef.current })
            });
          }
          if (!capabilityResponse.ok) throw new Error('Otorisasi upload tidak tersedia.');
          if (!capabilityResponse.ok) throw new Error('Otorisasi upload tidak valid.');
        }
        const base64Data = await convertFileToBase64(activeFile);

        const uploadResponse = await fetch('/api/ai/upload', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            ...(accessToken ? { 'Authorization': `Bearer ${accessToken}` } : {}),
          },
          body: JSON.stringify({
            fileBase64: base64Data,
            filename: activeFile.name,
            mimeType: activeFile.type,
            source: attachmentSource,
            conversationId: conversationIdRef.current
          }),
        });

        const uploadResult = await uploadResponse.json();
        if (!uploadResponse.ok || !uploadResult.success) {
          throw new Error(uploadResult.message || 'File tidak dapat diproses.');
        }

        uploadedAttachmentInfo = uploadResult.attachment;
      }

      setLoadingStatusText('Menyiapkan rekomendasi...');

      const recentHistory = history
        .filter(m => (m.sender === 'user' || m.sender === 'ai') && m.text !== 'AGM Assistant sedang memproses...')
        .slice(-6)
        .map(m => ({
          role: m.sender === 'user' ? 'user' : 'assistant',
          content: m.text
        }));

      const abortController = new AbortController();
      pollAbortControllerRef.current = abortController;

      const response = await fetch('/api/ai/chat', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(accessToken ? { 'Authorization': `Bearer ${accessToken}` } : {}),
        },
        signal: abortController.signal,
        body: JSON.stringify({
          message: userMessageText,
          conversationId: conversationIdRef.current,
          userId: userId,
          attachment: uploadedAttachmentInfo,
          currentDesignState: resolveDesignStateForPrompt(userMessageText),
          history: recentHistory
        }),
      });

      const responseText = await response.text();
      let data: any = {};
      try {
        data = responseText ? JSON.parse(responseText) : {};
      } catch {
        throw new Error(`Server response error (HTTP ${response.status})`);
      }

      if (!response.ok || data.success === false) {
        throw new Error(data.message || `Gagal mengirim permintaan.`);
      }

      if (
        typeof data.job_id !== 'string' ||
        typeof data.access_token !== 'string' ||
        !/^[A-Za-z0-9_-]{43}$/.test(data.access_token)
      ) {
        throw new Error('Respons job tidak memiliki kredensial akses yang valid.');
      }

      setCurrentJobAccessToken(data.access_token);
      setCurrentJobId(data.job_id);
      if (data.response) {
        handleJobCompleted('completed', data.response, undefined, 'Direct');
      }

    } catch (error: any) {
      const errorMessageText = `Error: ${error.message}`;
      setHistory(prev => prev.map(msg =>
        msg.text === 'AGM Assistant sedang memproses...'
          ? { id: msg.id || generateUuid(), sender: 'ai', text: errorMessageText, timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) }
          : msg
      ));
      setIsLoading(false);
      setLoadingStatusText('Sedang memproses...');
      setCurrentJobId(null);
      setCurrentJobAccessToken(null);
      console.error('Error sending message:', error);
    }
  };

  const [submittedRefNum, setSubmittedRefNum] = useState<string | null>(null);

  const submitCustomRequestToAdmin = async (formData?: { customerName?: string; customerPhone?: string; customerNotes?: string }) => {
    if (!activeDesignState || isSubmittingCustomReq) return;
    setIsSubmittingCustomReq(true);

    try {
      await supabase.auth.getUser();
      const { data: sessionData } = await supabase.auth.getSession();
      const accessToken = sessionData?.session?.access_token || null;

      const res = await fetch('/api/ai/custom-request', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(accessToken ? { 'Authorization': `Bearer ${accessToken}` } : {}),
        },
        body: JSON.stringify({
          conversationId: conversationIdRef.current,
          designState: activeDesignState,
          customerName: formData?.customerName,
          customerPhone: formData?.customerPhone,
          customerNotes: formData?.customerNotes
        })
      });

      const data = await res.json();
      if (!res.ok || !data.success) {
        throw new Error(data.message || 'Gagal mengajukan spesifikasi ke Admin.');
      }

      const refNum = data.reference_number || 'AGM-CUSTOM-REQUEST';
      setSubmittedRefNum(refNum);

      if (data.request_id) {
        setActiveCustomRequestId(data.request_id);
        try {
          localStorage.setItem('agm2_active_custom_req_id', data.request_id);
        } catch {}
      }

      if (data.access_token) {
        setActiveCustomRequestToken(data.access_token);
        try {
          localStorage.setItem('agm2_active_custom_req_token', data.access_token);
        } catch {}
      }

      setCustomRequestRecord({
        id: data.request_id,
        reference_number: refNum,
        status: data.status || 'submitted',
        visualization_url: data.visualization_url || activeDesignState?.visualization?.imageUrl || null,
        design_snapshot: activeDesignState,
        customer_name: formData?.customerName,
        customer_phone: formData?.customerPhone,
        customer_notes: formData?.customerNotes
      });
      setIsSubmittedCustomReq(true);

      setHistory(prev => [
        ...prev,
        {
          id: generateUuid(),
          sender: 'ai',
          text: `Spesifikasi custom furniture Anda telah berhasil diajukan ke Admin AGM dengan Nomor Referensi ${refNum}. Tim konsultan kami akan segera memeriksa rincian teknis dan menghubungi Anda untuk penawaran resmi.`,
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
        }
      ]);

    } catch (err: any) {
      alert(`Gagal mengirim pengajuan: ${err.message}`);
    } finally {
      setIsSubmittingCustomReq(false);
    }
  };

  const clearConversation = () => {
    setHistory([]);
    setSelectedFile(null);
    setActiveDesignState(null);
    setIsSubmittedCustomReq(false);
    setActiveCustomRequestId(null);
    setActiveCustomRequestToken(null);
    setCustomRequestRecord(null);
    if (fileInputRef.current) fileInputRef.current.value = '';
    const newId = generateUuid();
    conversationIdRef.current = newId;
    try {
      localStorage.removeItem('agm2_ai_chat_history');
      localStorage.removeItem('agm2_ai_active_design');
      localStorage.removeItem('agm2_active_custom_req_id');
      localStorage.removeItem('agm2_active_custom_req_token');
      localStorage.setItem('agm2_ai_conv_id', newId);
    } catch {}
    setCurrentJobId(null);
    setCurrentJobAccessToken(null);
    setIsLoading(false);
    setLoadingStatusText('Sedang memproses...');
  };

  const handlePaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    for (let i = 0; i < items.length; i++) {
      if (items[i].type.indexOf('image') !== -1) {
        const file = items[i].getAsFile();
        if (file) {
          e.preventDefault();
          setSelectedFile(file);
          setAttachmentSource('furniture_reference');
          break;
        }
      }
    }
  };

  return (
    <>
      {/* Floating launcher with animated AGM mark */}
      {!isOpen && (
        <div className="fixed bottom-4 right-4 sm:bottom-6 sm:right-6 z-[99999]">
          <button
            onClick={() => setIsOpen(true)}
            aria-label="Buka AGM Assistant"
            title="Tanya AGM Assistant"
            className="group relative animate-agm-float bg-[#181818] hover:bg-black text-white rounded-full w-16 h-16 shadow-lg active:scale-95 transition-all duration-300 flex items-center justify-center border border-[#E5E5E5] cursor-pointer overflow-hidden"
          >
            <span className="absolute inset-0 rounded-full bg-white/10 opacity-0 group-hover:opacity-100 transition-opacity duration-300" />
            <div className="absolute inset-1 flex items-center justify-center">
              <AGMAssistantMark variant="dark" className="w-12 h-12 relative" animateToggle={true} />
            </div>
            <span className="sr-only">Tanya AGM Assistant</span>
          </button>
        </div>
      )}

      {/* Dynamic Shell: Full-Screen Native Sheet on Mobile, Bounded Card on Desktop */}
      {isOpen && (
        <div
          className="fixed left-3 right-3 bottom-3 z-[99999] w-auto h-[min(72dvh,620px)] max-h-[calc(100dvh-1.5rem)] sm:left-auto sm:right-4 sm:bottom-4 sm:w-[min(380px,calc(100vw-2rem))] md:w-[min(440px,calc(100vw-3rem))] lg:w-[460px] sm:max-w-[calc(100vw-2rem)] sm:h-[min(480px,calc(100vh-2rem))] md:h-[min(560px,calc(100vh-3rem))] lg:h-[620px] sm:max-h-[calc(100vh-2rem)] bg-white rounded-3xl sm:rounded-2xl shadow-2xl border border-slate-300/80 flex flex-col overflow-hidden animate-fade-in font-sans"
        >
          {/* Header Bar - Compact Native Header */}
          <div className="flex items-center justify-between px-3 py-2 border-b border-slate-200/90 bg-white text-slate-900 select-none h-12 px-4 shrink-0">
            <div className="flex items-center gap-2.5">
              <AGMAssistantMark variant="light" className="w-5 h-5 text-slate-900 shrink-0" />
              <div>
                <h3 className="font-bold text-slate-900 text-xs sm:text-sm tracking-tight leading-none">AGM Assistant</h3>
              </div>
            </div>

            <div className="flex items-center gap-1">
              <button
                onClick={clearConversation}
                className="p-1.5 text-slate-400 hover:text-slate-700 rounded-md transition-colors cursor-pointer"
                title="Hapus percakapan"
                aria-label="Hapus percakapan"
              >
                <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
                </svg>
              </button>
              <button
                onClick={() => setIsOpen(false)}
                className="p-1.5 text-slate-400 hover:text-slate-900 rounded-md transition-colors cursor-pointer"
                title="Tutup AGM Assistant"
                aria-label="Tutup AGM Assistant"
              >
                <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                  <path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" />
                </svg>
              </button>
            </div>
          </div>

          {/* Canvas Area */}
          <div ref={chatWindowRef} className="flex-1 p-3 overflow-y-auto space-y-3 bg-slate-50/50 text-slate-900 text-xs sm:text-sm min-h-0 flex flex-col justify-start font-sans">
            {history.length === 0 ? (
              /* Intentional Editorial Commerce Layout Empty State */
              <div className="py-6 flex flex-col items-start justify-center px-2 my-auto max-w-sm">
                <AGMAssistantMark variant="light" className="w-7 h-7 text-slate-900 mb-3" />
                <h2 className="text-base sm:text-lg font-bold text-slate-900 tracking-tight leading-snug mb-2">
                  Cari furniture, tentukan ukuran,<br />atau rancang furniture custom Anda.
                </h2>
                <p className="text-xs text-slate-500 mb-5 leading-relaxed">
                  Saya dapat membantu Anda menemukan produk yang sesuai atau menyusun spesifikasi furniture sesuai kebutuhan.
                </p>

                {/* Editorial Primary Actions */}
                <div className="w-full space-y-2">
                  <button
                    onClick={() => sendMessage('Saya ingin mencari produk furniture dari katalog AGM')}
                    className="w-full py-2.5 px-3.5 bg-slate-900 text-white rounded-lg font-semibold text-xs text-left hover:bg-slate-800 transition-colors cursor-pointer flex items-center justify-between"
                  >
                    <span>Cari dari katalog</span>
                    <span>&rarr;</span>
                  </button>
                  <button
                    onClick={() => sendMessage('Saya ingin mulai desain custom furniture')}
                    className="w-full py-2.5 px-3.5 bg-white border border-slate-200 text-slate-900 rounded-lg font-semibold text-xs text-left hover:bg-slate-50 transition-colors cursor-pointer flex items-center justify-between"
                  >
                    <span>Rancang furniture custom</span>
                    <span>&rarr;</span>
                  </button>
                </div>

              </div>
            ) : (
              history.map((msg, index) => (
                <div key={msg.id || index} className={`flex ${msg.sender === 'user' ? 'justify-end' : 'justify-start'}`}>
                  {msg.sender === 'user' ? (
              <div className="max-w-[92%] sm:max-w-[78%] group flex items-center gap-1.5">
                      {editingMessageId === msg.id ? (
                        <div className="bg-slate-900 text-white rounded-xl p-3 border border-slate-700 shadow-md min-w-[240px] w-full">
                          <textarea
                            value={editingText}
                            onChange={(e) => setEditingText(e.target.value)}
                            className="w-full bg-slate-950 text-white border border-slate-700 rounded-lg p-2 text-xs focus:ring-1 focus:ring-slate-400 outline-none resize-none font-sans"
                            rows={3}
                            placeholder="Edit pesan Anda..."
                            autoFocus
                          />
                          <div className="flex items-center justify-end gap-1.5 mt-2">
                            <button
                              onClick={cancelEditingMessage}
                              className="px-2.5 py-1 text-[11px] font-medium text-slate-300 hover:text-white rounded bg-slate-800 hover:bg-slate-700 transition-colors cursor-pointer"
                            >
                              Batal
                            </button>
                            <button
                              onClick={() => saveAndResendMessage(msg.id)}
                              disabled={!editingText.trim() || isLoading}
                              className="px-2.5 py-1 text-[11px] font-semibold text-white bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 rounded transition-colors cursor-pointer flex items-center gap-1"
                            >
                              <span>Simpan &amp; Kirim</span>
                            </button>
                          </div>
                        </div>
                      ) : (
                        <>
                          <button
                            onClick={() => startEditingMessage(msg)}
                            className="opacity-70 sm:opacity-0 group-hover:opacity-100 transition-opacity p-1.5 rounded-md hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 shrink-0 cursor-pointer"
                            title="Edit pesan ini"
                          >
                            <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                              <path strokeLinecap="round" strokeLinejoin="round" d="M15.232 5.232l3.536 3.536m-2.036-5.036a2.5 2.5 0 113.536 3.536L6.5 21.036H3v-3.572L16.732 3.732z" />
                            </svg>
                          </button>
                          <div className="bg-slate-900 text-white rounded-lg px-3.5 py-2.5 text-[13.5px] sm:text-[14px] font-normal" style={{ color: '#ffffff', WebkitTextFillColor: '#ffffff' }}>
                            {msg.attachment && (
                              <div className="flex items-center gap-1.5 text-slate-300 border-b border-slate-800 pb-1.5 mb-1.5 text-xs">
                                <svg className="w-3.5 h-3.5 text-slate-400 shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2">
                                  <path strokeLinecap="round" strokeLinejoin="round" d="M15.172 7l-6.586 6.586a2 2 0 102.828 2.828l6.414-6.586a4 4 0 00-5.656-5.656l-6.415 6.585a6 6 0 108.486 8.486L20.5 13" />
                                </svg>
                                <span className="font-medium truncate max-w-[160px]">{msg.attachment.filename}</span>
                                <span className="text-[10px] text-slate-400 font-mono">({formatFileSize(msg.attachment.size)})</span>
                              </div>
                            )}
                            <p className="leading-relaxed whitespace-pre-wrap break-words text-white" style={{ color: '#ffffff', WebkitTextFillColor: '#ffffff' }}>{msg.text}</p>
                            <div className="flex items-center justify-end gap-1.5 mt-1 text-[10px]">
                              <button type="button" onClick={() => copyMessage(msg)} className="rounded-md p-1 text-slate-400 hover:bg-slate-700 hover:text-white" title="Salin pesan" aria-label="Salin pesan">
                                {copiedMessageId === msg.id ? (
                                  <span className="text-[9px] font-medium">✓</span>
                                ) : (
                                  <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2"><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15H4a2 2 0 01-2-2V4a2 2 0 012-2h9a2 2 0 012 2v1" /></svg>
                                )}
                              </button>
                              {msg.isEdited && (
                                <span className="text-[9px] text-slate-400 italic font-mono mr-1">(diedit)</span>
                              )}
                              <span className="text-[9px] font-mono text-slate-400">{msg.timestamp}</span>
                            </div>
                          </div>
                        </>
                      )}
                    </div>
                  ) : (
                    <div className="max-w-[95%] py-0.5 w-full">
                      {msg.text === 'AGM Assistant sedang memproses...' ? (
                        <div className="text-xs text-slate-500 font-medium py-1 animate-pulse">
                          {loadingStatusText}
                        </div>
                      ) : (
                        <div>
                          <div className="flex items-start gap-2">
                            <AGMAssistantMark variant="light" className="mt-0.5 h-6 w-6 shrink-0 opacity-90" />
                            <div className="min-w-0 flex-1 break-words text-slate-900">
                              <AIRichText text={msg.text} />
                            <div className="mt-1 flex items-center gap-1">
                              <button type="button" onClick={() => copyMessage(msg)} className="rounded-md border border-slate-200 bg-white px-2 py-0.5 text-[10px] text-slate-500 hover:bg-slate-100 hover:text-slate-800" title="Salin pesan">
                                {copiedMessageId === msg.id ? <span className="text-[9px] font-medium">✓</span> : <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2"><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15H4a2 2 0 01-2-2V4a2 2 0 012-2h9a2 2 0 012 2v1" /></svg>}
                              </button>
                            </div>
                            </div>
                          </div>

                          {!!msg.productRecommendations?.length && (
                            <>
                              <div className="mt-3 ml-8 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                                {msg.productRecommendations.map((product, idx) => (
                                  <AIProductCard key={product.id || `${product.name}-${idx}`} product={product} onOpenProduct={onOpenProduct} />
                                ))}
                              </div>
                              {!msg.text.toLowerCase().includes('konfirmasi') && (
                                <p className="mt-2 ml-8 text-[11px] leading-relaxed text-slate-500">
                                  Harga, diskon, stok, dan spesifikasi merupakan informasi referensi katalog
                                  yang perlu dikonfirmasi kembali kepada CS AGM sebelum pemesanan.
                                </p>
                              )}
                            </>
                          )}

                          {msg.designState && (
                            <DesignSummaryCard
                              design={msg.designState}
                              onUpdateDesign={() => {
                                setMessage("Saya ingin mengubah spesifikasi desain ini: ");
                              }}
                              onSubmitToAdmin={submitCustomRequestToAdmin}
                              isSubmitting={isSubmittingCustomReq}
                              isSubmitted={isSubmittedCustomReq}
                              submittedReferenceNumber={submittedRefNum}
                              customRequestRecord={customRequestRecord}
                              onCustomerQuotationResponse={async (reqId, action, note) => {
                                const { data: { session } } = await supabase.auth.getSession();
                                if (!session?.access_token) {
                                  throw new Error('Session Anda telah berakhir. Silakan login kembali.');
                                }

                                const response = await fetch('/api/customer/custom-request', {
                                  method: 'PATCH',
                                  headers: {
                                    'Content-Type': 'application/json',
                                    'Authorization': `Bearer ${session.access_token}`
                                  },
                                  body: JSON.stringify({
                                    requestId: reqId,
                                    action,
                                    note
                                  })
                                });

                                const result = await response.json();
                                if (!response.ok || !result.success) {
                                  throw new Error(result.error || 'Gagal memproses keputusan.');
                                }

                                setCustomRequestRecord((prev: any) => ({
                                  ...prev,
                                  status: result.request.status,
                                  customer_response: result.request.customer_response,
                                  responded_at: result.request.responded_at
                                }));
                              }}
                            />
                          )}
                        </div>
                      )}
                      <span className="block text-[9px] text-slate-400 font-mono mt-1">{msg.timestamp}</span>
                    </div>
                  )}
                </div>
              ))
            )}

            {!isLoading && currentJobId && (
              <div className="flex justify-start">
                <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 text-xs">
                  <p className="font-medium">Layanan sedang sibuk atau offline.</p>
                  <span className="text-[9px] opacity-75 mt-0.5 block font-mono">Job ID: {currentJobId}</span>
                </div>
              </div>
            )}
          </div>

          {/* Unified Composer Container */}
          <div className="px-2 pt-1.5 pb-[calc(0.4rem+env(safe-area-inset-bottom))] sm:p-2 border-t border-slate-200 bg-white shrink-0">
            <div className="relative mx-auto w-full max-w-3xl rounded-2xl border border-slate-200 bg-slate-50 p-2 shadow-sm transition-colors focus-within:border-slate-400 focus-within:bg-white focus-within:shadow-md">
              {selectedFile && (
                <div className="mb-1.5 flex min-w-0 items-center justify-between gap-2 rounded-xl bg-white px-2.5 py-1.5 text-xs text-slate-700 ring-1 ring-slate-200">
                  <div className="flex min-w-0 items-center gap-2">
                    <span className="shrink-0 rounded bg-slate-200 px-1.5 py-0.5 text-[10px] font-semibold text-slate-800">{getFileBadge(selectedFile.name)}</span>
                    <span className="truncate font-medium text-slate-900">{selectedFile.name}</span>
                    <span className="shrink-0 text-[10px] text-slate-400 font-mono">({formatFileSize(selectedFile.size)})</span>
                  </div>
                  <button type="button" onClick={() => { setSelectedFile(null); if (fileInputRef.current) fileInputRef.current.value = ''; }} className="shrink-0 rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700" title="Remove attachment" aria-label="Remove attachment">
                    <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2"><path strokeLinecap="round" strokeLinejoin="round" d="M6 18L18 6M6 6l12 12" /></svg>
                  </button>
                </div>
              )}
              {showAttachmentMenu && (
                <div className="absolute bottom-full left-0 z-20 mb-2 w-full rounded-xl border border-slate-200 bg-white p-1.5 text-xs shadow-xl sm:w-72">
                  {[['room_photo','Foto Ruangan','.jpg,.jpeg,.png,.webp','JPG, PNG, WEBP'],['furniture_reference','Referensi Furniture','.jpg,.jpeg,.png,.webp','JPG, PNG, WEBP'],['design_inspiration','Inspirasi Desain','.jpg,.jpeg,.png,.webp','JPG, PNG, WEBP'],['document','Dokumen','.pdf,.txt,.docx,.csv,.xlsx','PDF, DOCX, TXT']].map(([source,label,accept,types]) => (
                    <button key={source} type="button" onClick={() => { setAttachmentSource(source as typeof attachmentSource); if (fileInputRef.current) { fileInputRef.current.accept = accept; fileInputRef.current.click(); } }} className="flex min-h-11 w-full items-center justify-between rounded-lg px-3 text-left text-slate-700 hover:bg-slate-100"><span className="font-medium">{label}</span><span className="text-[10px] text-slate-400">{types}</span></button>
                  ))}
                </div>
              )}
              <input type="file" ref={fileInputRef} onChange={(e) => handleFileSelect(e, attachmentSource)} accept=".jpg,.jpeg,.png,.webp,.pdf,.txt,.docx,.csv,.xlsx" className="hidden" />
              <textarea
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !isLoading) { e.preventDefault(); sendMessage(); } }}
                onPaste={handlePaste}
                onFocus={() => setTimeout(() => { if (chatWindowRef.current) chatWindowRef.current.scrollTop = chatWindowRef.current.scrollHeight; }, 200)}
                placeholder={selectedFile ? "Tambahkan instruksi (opsional)..." : "Jelaskan kebutuhan furniture Anda..."}
                aria-label="Send message input"
                rows={1}
                disabled={isLoading}
                className="max-h-16 min-h-8 w-full resize-none overflow-y-auto bg-transparent px-1.5 py-0.5 text-xs leading-4 text-slate-900 placeholder:text-slate-400 focus:outline-none"
              />
              <div className="flex items-center justify-between gap-2 pt-1">
                <button type="button" onClick={() => setShowAttachmentMenu(prev => !prev)} disabled={isLoading} title="Tambahkan foto atau file" aria-label="Tambahkan foto atau file" className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md text-slate-500 transition-colors hover:bg-slate-200 hover:text-slate-900 disabled:opacity-30">
                  <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.8"><path strokeLinecap="round" strokeLinejoin="round" d="M18.364 5.636a9 9 0 010 12.728m0 0l-5.657 5.657a5 5 0 01-7.071 0 5 5 0 010-7.071l5.657-5.657a3 3 0 014.243 0 3 3 0 010 4.243l-4.242 4.242a1 1 0 01-1.414 0 1 1 0 010-1.414l4.242-4.242" /></svg>
                </button>
                <span className="hidden text-[10px] text-slate-400 sm:block">Enter kirim · Shift+Enter baris baru</span>
                {isLoading ? (
                  <button type="button" onClick={() => void handleStopGeneration()} aria-label="Hentikan proses AI" title="Hentikan proses AI (Stop)" className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-rose-600 text-white transition hover:bg-rose-700"><span className="h-2.5 w-2.5 rounded-sm bg-white" /></button>
                ) : (
                  <button type="button" onClick={() => sendMessage()} disabled={!message.trim() && !selectedFile} aria-label="Kirim pesan" className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-slate-900 text-white transition hover:bg-slate-700 disabled:cursor-not-allowed disabled:bg-slate-300"><svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="2.5"><path strokeLinecap="round" strokeLinejoin="round" d="M4.5 10.5L12 3m0 0l7.5 7.5M12 3v18" /></svg></button>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
};

export default AIChatWidget;

