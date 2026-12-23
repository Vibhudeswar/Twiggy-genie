export type DietType = "veg" | "jain" | "eggetarian" | "nonveg";

export interface UserProfile {
  user_id: string;
  full_name: string;
  diet: DietType;
  allergens: string[];
  default_budget: number | null;
  default_city: string;
  updated_at: string;
}

export interface Address {
  id: string;
  label: string;
  full_name?: string;
  phone?: string;
  house_number?: string;
  building?: string;
  street: string;
  area?: string;
  city: string;
  state?: string;
  pin_code?: string;
  delivery_instructions?: string;
  lat: number;
  lng: number;
  is_default: boolean;
  created_at: string;
}

export interface UserMe {
  id: string;
  email: string;
  is_eval_user: boolean;
  profile: UserProfile;
  addresses: Address[];
}

export type TrustStatus = "PASS" | "FAIL" | "UNKNOWN";

export interface TrustCheck {
  key: string;
  label: string;
  status: TrustStatus;
  detail: string;
}

export interface DishTrustReport {
  overall_status: TrustStatus;
  dietary: TrustStatus;
  allergen: TrustStatus;
  budget: TrustStatus;
  availability: TrustStatus;
  dish_availability?: TrustStatus;
  eta_status?: TrustStatus;
  estimated_eta_minutes: number;
  prep_minutes?: number | null;
  travel_minutes?: number | null;
  dispatch_buffer_minutes?: number | null;
  eta_source?: string;
  subtotal?: number | null;
  delivery_fee?: number | null;
  taxes?: number;
  other_charges?: number;
  total_with_delivery: number;
  request_budget?: number | null;
  default_budget?: number | null;
  effective_budget?: number | null;
  budget_strict?: boolean;
  budget_source?: string;
  recommendation_reason: string;
  checks: TrustCheck[];
}

export interface Dish {
  id: string;
  restaurant_id: string;
  name: string;
  veg_type: "veg" | "egg" | "nonveg";
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[] | null;
  allergen_info_verified: boolean;
  price: number;
  prep_minutes: number;
  travel_minutes?: number | null;
  dispatch_buffer_minutes?: number | null;
  estimated_eta_minutes?: number | null;
  delivery_fee?: number | null;
  total_with_delivery?: number | null;
  is_available?: boolean;
  rating: number;
  is_safe_for_user: boolean;
  safety_warnings: string[];
  trust?: DishTrustReport | null;
}

export interface Restaurant {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  description: string;
  lat: number;
  lng: number;
  rating: number;
  open_hours: string;
  is_open: boolean;
  price_band: number;
  distance_km: number;
  delivery_fee: number;
  estimated_eta_minutes: number;
  prep_minutes?: number | null;
  travel_minutes?: number | null;
  dispatch_buffer_minutes?: number | null;
  eta_source?: string;
  matching_dish_count?: number | null;
  matching_dishes?: Dish[];
}

export interface MenuResponse {
  restaurant: Restaurant;
  dishes: Dish[];
  filtered_unsafe_count: number;
}

export interface CartItem {
  id: string;
  dish_id: string;
  dish_name: string;
  veg_type: "veg" | "egg" | "nonveg";
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[] | null;
  prep_minutes?: number | null;
  quantity: number;
  unit_price: number;
  line_total: number;
}

export interface Cart {
  cart_id: string;
  restaurant_id: string | null;
  restaurant_name: string | null;
  version: number;
  items: CartItem[];
  subtotal: number;
  delivery_fee: number;
  taxes?: number;
  other_charges?: number;
  total_amount: number;
  eta_minutes: number | null;
  prep_minutes?: number | null;
  travel_minutes?: number | null;
  dispatch_buffer_minutes?: number | null;
  distance_km?: number | null;
  eta_source?: string;
  request_budget?: number | null;
  default_budget: number | null;
  effective_budget?: number | null;
  budget_strict?: boolean;
  exceeds_default_budget: boolean;
  trust?: DishTrustReport | null;
}

export interface OrderPreview {
  confirmation_id: string;
  restaurant_id: string;
  restaurant_name: string;
  cart_version: number;
  items: CartItem[];
  subtotal: number;
  delivery_fee: number;
  taxes?: number;
  other_charges?: number;
  total_amount: number;
  eta_minutes: number;
  prep_minutes?: number | null;
  travel_minutes?: number | null;
  dispatch_buffer_minutes?: number | null;
  distance_km?: number | null;
  eta_source?: string;
  request_budget?: number | null;
  default_budget?: number | null;
  effective_budget?: number | null;
  budget_strict?: boolean;
  max_eta?: number | null;
  can_confirm: boolean;
  trust?: DishTrustReport | null;
  requires_high_value_confirm: boolean;
  exceeds_default_budget: boolean;
  delivery_address?: Partial<Address> | null;
  expires_at: string;
}

export interface OrderItem {
  dish_id: string;
  dish_name: string;
  quantity: number;
  unit_price: number;
  line_total: number;
}

export interface OrderStatusEvent {
  status: string;
  note: string;
  created_at: string;
}

export interface Order {
  id: string;
  restaurant_id: string;
  restaurant_name: string;
  status: "PLACED" | "ACCEPTED" | "PREPARING" | "OUT_FOR_DELIVERY" | "DELIVERED" | "CANCELLED";
  subtotal: number;
  delivery_fee: number;
  taxes?: number;
  other_charges?: number;
  total_amount: number;
  eta_minutes: number;
  delivery_address: Partial<Address>;
  items: OrderItem[];
  events: OrderStatusEvent[];
  created_at: string;
  updated_at: string;
}

export interface ToolTrace {
  tool_name: string;
  status: "ok" | "blocked" | "error";
  summary: string;
  args: Record<string, unknown>;
  duration_ms: number;
}

export interface TokenUsage {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  estimated_cost_usd: number;
}

export interface AgentTiming {
  llm_latency_ms: number;
  tool_latency_ms: number;
  total_latency_ms: number;
  tool_call_count: number;
  cache_hits?: number;
}

export interface AgentChatResponse {
  session_id: string;
  reply: string;
  tool_traces: ToolTrace[];
  cart: Cart;
  pending_confirmation: OrderPreview | null;
  placed_order: Order | null;
  recommended_dishes?: Dish[];
  active_constraints?: Record<string, unknown>;
  token_usage: TokenUsage;
  timing?: AgentTiming;
  latency_ms: number;
}

export interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
  tool_traces?: ToolTrace[];
  pending_confirmation?: OrderPreview | null;
  placed_order?: Order | null;
  recommended_dishes?: Dish[];
  active_constraints?: Record<string, unknown>;
  token_usage?: TokenUsage;
  timing?: AgentTiming;
  latency_ms?: number;
}

export interface AgentSessionMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  tool_traces: ToolTrace[];
  token_usage: Partial<TokenUsage>;
  created_at: string;
}

export interface AgentSession {
  id: string;
  pending_confirmation_id: string | null;
  messages: AgentSessionMessage[];
  created_at: string;
  updated_at: string;
}
