export type AddedBy = { name: string; qty: number };

export type CartLine = {
  dish_id: string;
  name: string;
  price: number;
  qty: number;
  line_total: number;
  added_by?: AddedBy[]; // group order: friends who added some of it
};

export type Cart = {
  restaurant_id: string | null;
  restaurant_name: string | null;
  items: CartLine[];
  total: number;
  item_count: number;
};

export type Preview = {
  confirmation_id: string;
  expires_at: string;
  restaurant_id: string;
  restaurant_name: string;
  items: CartLine[];
  total: number;
  eta_minutes: number;
  budget: number;
  budget_warning: string | null;
  requires_extra_confirmation: boolean;
  delivery_address?: string | null;
  warnings: string[];
};

export type OrderStatus = "PLACED" | "ACCEPTED" | "PREPARING" | "OUT_FOR_DELIVERY" | "DELIVERED" | "CANCELLED";

export type Order = {
  id: number;
  restaurant_id: string;
  restaurant_name: string;
  status: OrderStatus;
  total: number;
  placed_at: string;
  eta_minutes: number;
  items: CartLine[];
  can_cancel: boolean;
  delivery_address?: string | null;
};

/** What a friend sees with a share link. */
export type GroupView = {
  restaurant_name: string | null;
  expires_at: string;
  items: CartLine[];
  total: number;
  dishes: { id: string; name: string; price: number; veg_type: string; spice_level: number; allergens: string[] }[];
};

export type SuggestedDish = {
  dish_id: string;
  name: string;
  price: number;
  rating: number;
  restaurant_name: string;
  cuisine: string;
};

export type Suggestions = {
  meal: string;
  title: string;
  centre: { latitude: number; longitude: number };
  weather: { temperature_c: number; condition: "clear" | "cloudy" | "rain" | "snow" } | null;
  weather_note: string | null;
  dishes: SuggestedDish[];
};

export type Profile = {
  address: string | null;
  city: string;
  diet: string;
  allergens: string[];
  default_budget: number;
};

export type ConversationSummary = { id: number; title: string; updated_at: string };

export type HistoryMessage = {
  role: "user" | "assistant" | "tool";
  turn: number;
  content: string;
  tool_calls: { id: string; function: { name: string; arguments: string } }[] | null;
  tool_name: string | null;
  tool_call_id: string | null;
  summary?: string;
  is_error?: boolean;
  code?: string | null;
};

export type Usage = { llm_calls: number; input_tokens: number; output_tokens: number; provider: string | null; model: string | null };

export type ChatEvent =
  | { type: "start"; data: { conversation_id: number } }
  | { type: "text_delta"; data: { text: string } }
  | { type: "text_reset"; data: { text: string } }
  | { type: "tool_call"; data: { id: string; name: string; arguments: unknown } }
  | {
      type: "tool_result";
      data: { id: string; name: string; summary: string; is_error: boolean; code: string | null; data?: unknown };
    }
  | { type: "cart"; data: Cart }
  | { type: "done"; data: { conversation_id: number; turn?: number; tool_steps?: number; usage?: Usage } }
  | { type: "error"; data: { code: string; message: string } };

export const DIETS = ["veg", "eggetarian", "nonveg", "jain"] as const;
export const ALLERGENS = ["dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"] as const;
// The 6 cities in the restaurant data. The API checks the city too.
export const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"] as const;
