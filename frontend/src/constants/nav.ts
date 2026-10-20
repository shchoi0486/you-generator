import {
  Clapperboard,
  Megaphone,
  Send,
  Folder,
  Film,
  Settings as SettingsIcon,
  ChefHat,
  ShoppingBag,
  Lightbulb,
  Plane,
  Users,
  Smile,
  Package,
  Shirt,
  LayoutTemplate,
  Globe,
  PenLine,
} from 'lucide-react';

export type MenuId = 'Home' | 'Marketing' | 'Posting' | 'Projects' | 'Editor' | 'Settings';

export interface NavChild {
  id: string;
  label: string;
  icon: React.FC<{ size: number; className?: string }>;
  /** 자동화 영상: 템플릿/카테고리 선택에 사용 */
  tplId?: string;
  /** 자동화 영상: 숏폼 카테고리 id */
  cat?: string;
}

export interface NavItem {
  id: MenuId;
  label: string;
  icon: React.FC<{ size: number; className?: string }>;
  children?: NavChild[];
}

export const NAV_ITEMS: NavItem[] = [
  {
    id: 'Home',
    label: 'AI 자동화 영상',
    icon: Clapperboard,
    children: [
      { id: 'shop_short', label: '쇼핑 쇼츠', icon: ShoppingBag, tplId: 'shop_short' },
      { id: 'recipe_short', label: '요리 / 레시피', icon: ChefHat, tplId: 'recipe_short', cat: 'recipe_short' },
      { id: 'review_short', label: '제품 리뷰 / 추천', icon: ShoppingBag, tplId: 'review_short', cat: 'review_short' },
      { id: 'knowledge_short', label: '지식 / 정보 전달', icon: Lightbulb, tplId: 'knowledge_short', cat: 'knowledge_short' },
      { id: 'travel_short', label: '여행 / 브이로그', icon: Plane, tplId: 'travel_short', cat: 'travel_short' },
      { id: 'news_duo', label: '뉴스 / 이슈 브리핑', icon: Users, tplId: 'news_duo' },
      { id: 'shorts_lab', label: '숏폼 분석·재창작', icon: Clapperboard, tplId: 'shorts_lab' },
    ],
  },
  {
    id: 'Marketing',
    label: 'AI 마케팅',
    icon: Megaphone,
    children: [
      { id: 'ad', label: '광고 영상', icon: Clapperboard },
      { id: 'influencer', label: '인플루언서 쇼츠', icon: Smile },
      { id: 'product', label: 'AI 제품컷', icon: Package },
      { id: 'model', label: 'AI 모델컷', icon: Shirt },
      { id: 'detail', label: '상세페이지', icon: LayoutTemplate },
    ],
  },
  {
    id: 'Posting',
    label: 'AI 포스팅',
    icon: Send,
    children: [
      { id: 'wordpress', label: 'WordPress 연동', icon: Globe },
      { id: 'naver', label: 'Naver 연동', icon: Globe },
      { id: 'write', label: '글 작성', icon: PenLine },
    ],
  },
  { id: 'Projects', label: '프로젝트', icon: Folder },
  { id: 'Editor', label: '에디터', icon: Film },
  { id: 'Settings', label: '설정', icon: SettingsIcon },
];

export const MENU_LABEL: Record<MenuId, string> = NAV_ITEMS.reduce(
  (acc, item) => ({ ...acc, [item.id]: item.label }),
  {} as Record<MenuId, string>,
);

export function findNavItem(id: string): NavItem | undefined {
  return NAV_ITEMS.find((item) => item.id === id);
}

export function findNavChild(menuId: string, childId: string): NavChild | undefined {
  return findNavItem(menuId)?.children?.find((c) => c.id === childId);
}