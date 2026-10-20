import React from 'react';
import { ChevronRight } from 'lucide-react';
import { NAV_ITEMS, type MenuId } from '../constants/nav';

interface SidebarProps {
  activeMenu: string;
  setActiveMenu: (menu: string) => void;
  activeSub?: string | null;
  onSelectSub?: (menu: MenuId, childId: string) => void;
}

const Sidebar: React.FC<SidebarProps> = ({
  activeMenu,
  setActiveMenu,
  activeSub = null,
  onSelectSub,
}) => {
  // 서브메뉴 펼침 상태 — 아코디언: 한 번에 하나만 열린다.
  // 활성 메뉴라고 강제로 펼치지 않으므로 접었다/펴기를 자유롭게 반복할 수 있다.
  const [openMenu, setOpenMenu] = React.useState<string | null>('Home');

  // 부모 클릭: 메뉴 이동 + 서브메누 토글(열려 있으면 닫고, 닫혀 있으면 연다)
  const handleParentClick = (id: string, hasChildren: boolean) => {
    setActiveMenu(id);
    if (hasChildren) setOpenMenu((prev) => (prev === id ? null : id));
  };

  return (
    <aside className="w-64 bg-white border-r border-gray-200 flex flex-col p-4 z-20 shadow-sm shrink-0">
      <div className="flex items-center gap-2 px-2 py-6 mb-4">
        <div className="w-8 h-8 bg-indigo-600 rounded-lg flex items-center justify-center text-white">
          <svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden>
            <path d="M4 6h11a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H4V6Zm0 7h11a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2H4v-7Z" />
          </svg>
        </div>
        <span className="font-extrabold text-xl tracking-tight text-gray-900">
          VideoCreator<span className="text-indigo-600">.pro</span>
        </span>
      </div>

      <nav className="flex-1 space-y-1 overflow-y-auto custom-scrollbar">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const active = activeMenu === item.id;
          const open = openMenu === item.id;
          const hasChildren = !!item.children?.length;

          return (
            <div key={item.id}>
              <button
                onClick={() => handleParentClick(item.id, hasChildren)}
                className={`w-full flex items-center gap-3 px-4 py-3 rounded-lg transition-all ${
                  active
                    ? 'bg-indigo-600 text-white shadow-lg shadow-indigo-200'
                    : 'text-gray-500 hover:bg-gray-100'
                }`}
              >
                <Icon size={18} />
                <span className="font-medium text-sm flex-1 text-left">{item.label}</span>
                {hasChildren && (
                  <ChevronRight
                    size={14}
                    className={`shrink-0 transition-transform ${
                      open ? 'rotate-90' : ''
                    } ${active ? 'text-white/70' : 'text-gray-300'}`}
                  />
                )}
              </button>

              {hasChildren && open && (
                <div className="mt-1 mb-2 pl-3 ml-4 border-l border-gray-200 space-y-0.5 animate-submenu-in">
                  {item.children!.map((child) => {
                    const ChildIcon = child.icon;
                    const childActive =
                      active && activeSub === child.id;
                    return (
                      <button
                        key={child.id}
                        onClick={() => onSelectSub?.(item.id, child.id)}
                        className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-left transition-all ${
                          childActive
                            ? 'bg-indigo-50 text-indigo-700 font-bold'
                            : 'text-gray-500 hover:bg-gray-100 hover:text-gray-700'
                        }`}
                      >
                        <ChildIcon
                          size={14}
                          className={childActive ? 'text-indigo-600' : 'text-gray-400'}
                        />
                        <span className="text-[13px] leading-tight">{child.label}</span>
                      </button>
                    );
                  })}
                </div>
              )}
            </div>
          );
        })}
      </nav>
    </aside>
  );
};

export default React.memo(Sidebar);