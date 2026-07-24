import { Link } from 'react-router-dom';
import { useAdminStore } from '@/store/adminStore';
import {
  LayoutDashboard,
  Database,
  Layers,
  Printer,
  Gauge,
  Code2,
  Settings,
  ArrowRight,
  Users,
  FileText,
  Package,
} from 'lucide-react';

export default function AdminDashboard() {
  const { materials, printers, processes } = useAdminStore();

  const configCards = [
    {
      title: 'Materials',
      description: 'Configure materials and pricing',
      icon: Database,
      href: '/admin/materials',
      count: materials.length,
      color: 'bg-blue-500/10 text-blue-500',
    },
    {
      title: 'Processes',
      description: 'Printing technologies',
      icon: Layers,
      href: '/admin/processes',
      count: processes.length,
      color: 'bg-purple-500/10 text-purple-500',
    },
    {
      title: 'Printers',
      description: 'Manage printer fleet',
      icon: Printer,
      href: '/admin/printers',
      count: printers.length,
      color: 'bg-emerald-500/10 text-emerald-500',
    },
    {
      title: 'Infill & Precision',
      description: 'Quality options',
      icon: Gauge,
      href: '/admin/infill',
      color: 'bg-amber-500/10 text-amber-500',
    },
    {
      title: 'Pricing Engine',
      description: 'Settings, process parameters, DFM rules & charges',
      icon: Code2,
      href: '/admin/engine',
      color: 'bg-cyan-500/10 text-cyan-500',
    },
    {
      title: 'Settings',
      description: 'System configuration',
      icon: Settings,
      href: '/admin/settings',
      color: 'bg-slate-500/10 text-slate-500',
    },
  ];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="animate-fade-in">
        <div className="flex items-center gap-3 mb-1">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl gradient-primary shadow-glow">
            <LayoutDashboard className="h-5 w-5 text-primary-foreground" />
          </div>
          <h1 className="text-3xl font-bold text-foreground">Admin Dashboard</h1>
        </div>
        <p className="text-muted-foreground ml-[52px]">
          System configuration and management
        </p>
      </div>

      {/* Quick Links to Other Portals */}
      <div className="grid gap-4 sm:grid-cols-2">
        <Link
          to="/"
          className="card-industrial p-4 hover:border-primary/50 transition-colors group"
        >
          <div className="flex items-center gap-4">
            <div className="h-12 w-12 rounded-xl bg-primary/10 flex items-center justify-center">
              <Users className="h-6 w-6 text-primary" />
            </div>
            <div className="flex-1">
              <h3 className="font-semibold text-foreground">Customer Portal</h3>
              <p className="text-sm text-muted-foreground">View customer-facing experience</p>
            </div>
            <ArrowRight className="h-5 w-5 text-muted-foreground group-hover:text-primary transition-colors" />
          </div>
        </Link>
        <Link
          to="/internal"
          className="card-industrial p-4 hover:border-primary/50 transition-colors group"
        >
          <div className="flex items-center gap-4">
            <div className="h-12 w-12 rounded-xl bg-amber-500/10 flex items-center justify-center">
              <FileText className="h-6 w-6 text-amber-500" />
            </div>
            <div className="flex-1">
              <h3 className="font-semibold text-foreground">Internal Portal</h3>
              <p className="text-sm text-muted-foreground">Quotes and order management</p>
            </div>
            <ArrowRight className="h-5 w-5 text-muted-foreground group-hover:text-primary transition-colors" />
          </div>
        </Link>
      </div>

      {/* Stats */}
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="card-industrial p-5">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-lg bg-blue-500/10 flex items-center justify-center">
              <Database className="h-5 w-5 text-blue-500" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground">{materials.length}</p>
              <p className="text-sm text-muted-foreground">Materials</p>
            </div>
          </div>
        </div>
        <div className="card-industrial p-5">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-lg bg-emerald-500/10 flex items-center justify-center">
              <Printer className="h-5 w-5 text-emerald-500" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground">{printers.length}</p>
              <p className="text-sm text-muted-foreground">Printers</p>
            </div>
          </div>
        </div>
        <div className="card-industrial p-5">
          <div className="flex items-center gap-3">
            <div className="h-10 w-10 rounded-lg bg-purple-500/10 flex items-center justify-center">
              <Layers className="h-5 w-5 text-purple-500" />
            </div>
            <div>
              <p className="text-2xl font-bold text-foreground">{processes.length}</p>
              <p className="text-sm text-muted-foreground">Processes</p>
            </div>
          </div>
        </div>
      </div>

      {/* Configuration Cards */}
      <div>
        <h2 className="text-lg font-semibold text-foreground mb-4">Configuration</h2>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {configCards.map((card, index) => (
            <Link
              key={card.href}
              to={card.href}
              className="card-industrial p-5 hover:border-primary/50 transition-all group animate-fade-in"
              style={{ animationDelay: `${index * 50}ms` }}
            >
              <div className="flex items-start gap-4">
                <div className={`h-12 w-12 rounded-xl ${card.color} flex items-center justify-center`}>
                  <card.icon className="h-6 w-6" />
                </div>
                <div className="flex-1">
                  <div className="flex items-center justify-between">
                    <h3 className="font-semibold text-foreground">{card.title}</h3>
                    {card.count !== undefined && (
                      <span className="text-xs font-mono text-muted-foreground">
                        {card.count}
                      </span>
                    )}
                  </div>
                  <p className="text-sm text-muted-foreground mt-1">{card.description}</p>
                </div>
              </div>
              <div className="mt-4 flex items-center text-sm text-primary opacity-0 group-hover:opacity-100 transition-opacity">
                <span>Configure</span>
                <ArrowRight className="h-4 w-4 ml-1" />
              </div>
            </Link>
          ))}
        </div>
      </div>
    </div>
  );
}
