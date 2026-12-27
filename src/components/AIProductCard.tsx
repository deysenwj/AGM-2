import { useState } from 'react';
import type { FC } from 'react';

export interface AIProductRecommendation {
  id?: string;
  name: string;
  subcategory?: string;
  price?: number;
  discount?: number;
  final_price?: number | PriceClassification;
  stock?: number;
  unit?: string;
  image_url?: string;
}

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

const WHATSAPP_NUMBER = '6289694127723';

const optimizeImageUrl = (url?: string) => {
  const clean = typeof url === 'string' ? url.trim() : '';
  if (!clean) return '';
  return clean.includes('res.cloudinary.com') && clean.includes('/upload/')
    ? clean.replace('/upload/', '/upload/f_auto,q_auto,w_320,c_limit/')
    : clean;
};

const whatsappUrlFor = (product: AIProductRecommendation) => {
  const text = [
    'Halo Toko AGM 2 (Ketapang), saya berminat dan ingin menanyakan detail produk:',
    `- Nama: ${product.name}`,
    `- Kategori: ${product.subcategory || 'Produk katalog'}`,
  ].join('\n');
  return `https://wa.me/${WHATSAPP_NUMBER}?text=${encodeURIComponent(text)}`;
};

export const AIProductCard: FC<{ product: AIProductRecommendation; onOpenProduct?: (product: AIProductRecommendation) => void }> = ({ product, onOpenProduct }) => {
  const [imageFailed, setImageFailed] = useState(false);
  const imageUrl = optimizeImageUrl(product.image_url);

  return (
    <article className="flex min-w-0 gap-3 rounded-lg border border-slate-200/90 bg-white p-3.5 rounded-2xl transition-all hover:border-slate-400 hover:shadow-md">
      <div className="h-20 w-20 shrink-0 overflow-hidden rounded-xl bg-slate-50 border border-slate-100">
        {imageUrl && !imageFailed ? (
          <img
            src={imageUrl}
            alt=""
            aria-hidden="true"
            loading="lazy"
            decoding="async"
            onError={() => setImageFailed(true)}
            className="h-full w-full object-cover"
          />
        ) : (
          <div className="flex h-full w-full items-center justify-center text-slate-300" aria-label="Foto produk tidak tersedia">
            <svg className="h-6 w-6" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
              <path strokeLinecap="round" strokeLinejoin="round" d="M4 16l4.6-4.6a2 2 0 012.8 0L16 16l2-2a2 2 0 012.8 0L20 14M6 20h12a2 2 0 002-2V6a2 2 0 00-2-2H6a2 2 0 002 2v12a2 2 0 002 2z" />
            </svg>
          </div>
        )}
      </div>

      <div className="min-w-0 flex-1">
        <p className="line-clamp-2 text-[13px] font-semibold leading-snug text-slate-900 sm:text-sm">{product.name}</p>
        {product.subcategory && (
          <p className="mt-1 inline-flex max-w-full truncate rounded-full bg-[#F7F7F7] px-2 py-0.5 text-[10px] font-medium uppercase tracking-wide text-slate-500">{product.subcategory}</p>
        )}
        {onOpenProduct && product.id && (
          <button
            type="button"
            onClick={() => onOpenProduct(product)}
            className="mt-1.5 mr-1 inline-flex items-center rounded-md border border-slate-300 px-2 py-1 text-[10px] font-semibold text-slate-700 transition-colors hover:bg-slate-100 focus:outline-none focus:ring-2 focus:ring-slate-400"
            aria-label={`Lihat detail ${product.name}`}
          >
            Detail Produk
          </button>
        )}
        <a
          href={whatsappUrlFor(product)}
          target="_blank"
          rel="noopener noreferrer"
          className="mt-1.5 inline-flex items-center gap-1 rounded-md bg-emerald-600 px-2 py-1 text-[10px] font-semibold text-white transition-colors hover:bg-emerald-700 focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:ring-offset-1"
          aria-label={`Tanya WhatsApp tentang ${product.name}`}
        >
          Tanya WA
        </a>
      </div>
    </article>
  );
};
