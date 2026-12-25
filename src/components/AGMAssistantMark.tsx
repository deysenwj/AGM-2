// src/components/AGMAssistantMark.tsx
import React, { useState, useEffect } from 'react';

interface AGMAssistantMarkProps {
  className?: string;
  variant?: 'light' | 'dark' | 'monochrome';
  animateToggle?: boolean;
}

/**
 * AGM Assistant Logo Mark with continuous Robot <-> Question Mark animation
 * using the user-uploaded robot image asset and transparent background.
 * Fully safe timer cleanup and TypeScript variant compatibility.
 */
export const AGMAssistantMark: React.FC<AGMAssistantMarkProps> = ({
  className = "w-5 h-5",
  animateToggle = false
}) => {
  const [showQuestion, setShowQuestion] = useState(false);
  const [isFading, setIsFading] = useState(false);

  useEffect(() => {
    if (!animateToggle) return;

    // Respect prefers-reduced-motion
    const mediaQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
    if (mediaQuery.matches) {
      return;
    }

    let fadeTimer: NodeJS.Timeout | null = null;
    let toggleTimer: NodeJS.Timeout | null = null;

    const runAnimationCycle = () => {
      setIsFading(true);
      fadeTimer = setTimeout(() => {
        setShowQuestion(prev => !prev);
        setIsFading(false);
      }, 400);

      toggleTimer = setTimeout(runAnimationCycle, 3500);
    };

    const initialTimeout = setTimeout(runAnimationCycle, 3500);

    return () => {
      clearTimeout(initialTimeout);
      if (fadeTimer) clearTimeout(fadeTimer);
      if (toggleTimer) clearTimeout(toggleTimer);
    };
  }, [animateToggle]);

  if (animateToggle) {
    return (
      <div className={`relative flex items-center justify-center ${className}`}>
        <div
          className={`absolute inset-0 flex items-center justify-center transition-all duration-400 transform ${
            isFading ? 'opacity-0 scale-90' : 'opacity-100 scale-100'
          }`}
        >
          {showQuestion ? (
            <span className="text-white font-extrabold text-2xl select-none leading-none flex items-center justify-center w-full h-full">?</span>
          ) : (
            <img
              src="/assistant-logo.png"
              alt="AGM Assistant"
              className="w-full h-full object-contain filter drop-shadow-sm"
            />
          )}
        </div>
      </div>
    );
  }

  return (
    <img
      src="/assistant-logo.png"
      alt="AGM Assistant"
      className={`${className} object-contain`}
    />
  );
};

export default AGMAssistantMark;
