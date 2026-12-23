export const CUISINE_STYLES: Record<
  string,
  { gradient: string; emoji: string; accent: string }
> = {
  "South Indian": {
    gradient: "from-amber-500/90 via-orange-500/85 to-yellow-600/90",
    emoji: "🥘",
    accent: "bg-amber-100 text-amber-900",
  },
  "North Indian": {
    gradient: "from-orange-600/90 via-red-500/85 to-amber-500/90",
    emoji: "🍛",
    accent: "bg-orange-100 text-orange-900",
  },
  Biryani: {
    gradient: "from-rose-600/90 via-orange-600/85 to-amber-500/90",
    emoji: "🍚",
    accent: "bg-rose-100 text-rose-900",
  },
  Chinese: {
    gradient: "from-red-600/90 via-rose-500/85 to-orange-500/90",
    emoji: "🥢",
    accent: "bg-red-100 text-red-900",
  },
  "Street Food": {
    gradient: "from-yellow-500/90 via-orange-500/85 to-rose-500/90",
    emoji: "🥙",
    accent: "bg-yellow-100 text-yellow-900",
  },
  Healthy: {
    gradient: "from-emerald-600/90 via-teal-500/85 to-lime-500/90",
    emoji: "🥗",
    accent: "bg-emerald-100 text-emerald-900",
  },
  Seafood: {
    gradient: "from-sky-600/90 via-cyan-500/85 to-teal-500/90",
    emoji: "🦐",
    accent: "bg-sky-100 text-sky-900",
  },
  Desserts: {
    gradient: "from-pink-500/90 via-rose-500/85 to-amber-400/90",
    emoji: "🍮",
    accent: "bg-pink-100 text-pink-900",
  },
};

export function getCuisineVisual(cuisine: string) {
  return (
    CUISINE_STYLES[cuisine] || {
      gradient: "from-orange-500/90 to-amber-500/90",
      emoji: "🍽️",
      accent: "bg-orange-100 text-orange-900",
    }
  );
}

export function getDishEmoji(dishName: string, cuisine?: string): string {
  const n = dishName.toLowerCase();
  if (n.includes("biryani") || n.includes("rice")) return "🍛";
  if (n.includes("dosa") || n.includes("idli") || n.includes("vada")) return "🥞";
  if (n.includes("paneer") || n.includes("curry") || n.includes("masala") || n.includes("dal")) return "🍲";
  if (n.includes("noodle") || n.includes("manchurian") || n.includes("momos")) return "🍜";
  if (n.includes("salad") || n.includes("quinoa") || n.includes("sprouts")) return "🥗";
  if (n.includes("prawn") || n.includes("fish") || n.includes("crab")) return "🦐";
  if (n.includes("gulab") || n.includes("rasmalai") || n.includes("custard") || n.includes("chikki")) return "🍨";
  if (n.includes("chaat") || n.includes("puri") || n.includes("bhaji") || n.includes("vada pav")) return "🌮";
  return getCuisineVisual(cuisine || "").emoji;
}

export const ALLERGEN_OPTIONS = [
  { id: "peanut", label: "Peanut" },
  { id: "tree_nut", label: "Tree Nut" },
  { id: "dairy", label: "Dairy" },
  { id: "gluten", label: "Gluten" },
  { id: "soy", label: "Soy" },
  { id: "egg", label: "Egg" },
  { id: "shellfish", label: "Shellfish" },
];

export const CITIES = [
  "Bengaluru",
  "Mumbai",
  "Delhi",
  "Hyderabad",
  "Pune",
  "Chennai",
];
