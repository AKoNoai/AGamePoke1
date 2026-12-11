interface Props {
  element: string;
  color: string;
  rarity: string;
  size?: number;
}

export const ELEMENT_LABELS: Record<string, { label: string; icon: string }> = {
  fire:     { label: "Lửa",       icon: "🔥" },
  water:    { label: "Nước",      icon: "💧" },
  grass:    { label: "Cỏ",        icon: "🌿" },
  electric: { label: "Sét",       icon: "⚡" },
  light:    { label: "Ánh Sáng",  icon: "✨" },
};

export function MonsterArt({ element, color, rarity, size = 64 }: Props) {
  const glow = rarity === "UR" ? 0.55 : rarity === "SSR" ? 0.42 : 0.25;
  return (
    <svg width={size} height={size} viewBox="0 0 80 80" fill="none" aria-hidden="true">
      <defs>
        <radialGradient id={`g-${element}-${color.replace("#", "")}`} cx="50%" cy="45%" r="55%">
          <stop offset="0%" stopColor={color} stopOpacity={glow} />
          <stop offset="100%" stopColor={color} stopOpacity="0" />
        </radialGradient>
      </defs>
      <circle cx="40" cy="40" r="36" fill={`url(#g-${element}-${color.replace("#", "")})`} />
      {/* Original geometric creature crest by element */}
      {element === "fire" && (
        <g>
          <path d="M40 12 C52 24 58 34 56 48 C54 60 46 66 40 66 C34 66 26 60 24 48 C22 34 28 24 40 12 Z" fill={color} opacity="0.92" />
          <path d="M40 28 C46 36 48 44 46 53 C44 59 36 59 34 53 C32 44 34 36 40 28 Z" fill="#fef08a" />
          <circle cx="33" cy="44" r="3" fill="#0f172a" />
          <circle cx="47" cy="44" r="3" fill="#0f172a" />
        </g>
      )}
      {element === "water" && (
        <g>
          <path d="M40 14 C56 32 60 44 56 54 C52 64 28 64 24 54 C20 44 24 32 40 14 Z" fill={color} opacity="0.92" />
          <path d="M24 48 Q40 40 56 48 Q40 62 24 48 Z" fill="#bae6fd" opacity="0.7" />
          <circle cx="33" cy="43" r="3" fill="#0f172a" />
          <circle cx="47" cy="43" r="3" fill="#0f172a" />
        </g>
      )}
      {element === "grass" && (
        <g>
          <ellipse cx="40" cy="46" rx="20" ry="18" fill={color} opacity="0.92" />
          <path d="M40 28 C34 14 22 14 20 22 C28 28 34 30 40 28 Z" fill="#86efac" />
          <path d="M40 28 C46 14 58 14 60 22 C52 28 46 30 40 28 Z" fill="#4ade80" />
          <circle cx="33" cy="44" r="3" fill="#0f172a" />
          <circle cx="47" cy="44" r="3" fill="#0f172a" />
        </g>
      )}
      {element === "electric" && (
        <g>
          <polygon points="40,12 58,34 48,38 56,64 24,42 34,38 24,22" fill={color} opacity="0.95" />
          <circle cx="34" cy="36" r="3" fill="#0f172a" />
          <circle cx="46" cy="36" r="3" fill="#0f172a" />
        </g>
      )}
      {element === "light" && (
        <g>
          <polygon points="40,10 47,29 67,31 51,44 56,64 40,53 24,64 29,44 13,31 33,29" fill={color} opacity="0.94" />
          <circle cx="40" cy="40" r="11" fill="#fdf4ff" opacity="0.88" />
          <circle cx="36" cy="39" r="2.6" fill="#0f172a" />
          <circle cx="44" cy="39" r="2.6" fill="#0f172a" />
        </g>
      )}
    </svg>
  );
}
