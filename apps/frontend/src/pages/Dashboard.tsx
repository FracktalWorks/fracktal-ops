import { Link } from 'react-router-dom';
import { MainLayout } from '@/components/layout/MainLayout';
import { StatCard } from '@/components/dashboard/StatCard';
import { RecentQuotesTable } from '@/components/dashboard/RecentQuotesTable';
import { mockDashboardStats, mockRecentQuotes } from '@/lib/mockData';
import { FileText, TrendingUp, IndianRupee, Users, Plus, ArrowRight, Printer, Database, Sparkles } from 'lucide-react';

export default function Dashboard() {
  return (
    <MainLayout>
      <div className="space-y-8">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div className="animate-fade-in">
            <div className="flex items-center gap-3 mb-1">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl gradient-primary">
                <Sparkles className="h-5 w-5 text-primary-foreground" />
              </div>
              <h1 className="text-3xl font-bold text-foreground">Dashboard</h1>
            </div>
            <p className="text-muted-foreground">
              Manufacturing intelligence at a glance
            </p>
          </div>
          <Link to="/quote/new" className="btn-primary group">
            <Plus className="h-4 w-4" />
            New Quote
            <ArrowRight className="h-4 w-4 opacity-0 -ml-2 group-hover:opacity-100 group-hover:ml-0 transition-all" />
          </Link>
        </div>

        {/* Stats Grid */}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <StatCard
            label="Total Quotes"
            value={mockDashboardStats.totalQuotes.toLocaleString()}
            icon={<FileText className="h-5 w-5" />}
            trend={{ value: 12.5, isPositive: true }}
            delay={0}
          />
          <StatCard
            label="This Week"
            value={mockDashboardStats.quotesThisWeek}
            icon={<TrendingUp className="h-5 w-5" />}
            trend={{ value: 8.2, isPositive: true }}
            delay={50}
          />
          <StatCard
            label="Avg. Quote Value"
            value={`₹${mockDashboardStats.avgQuoteValue.toFixed(2)}`}
            icon={<IndianRupee className="h-5 w-5" />}
            trend={{ value: 3.1, isPositive: false }}
            delay={100}
          />
          <StatCard
            label="Conversion Rate"
            value={`${mockDashboardStats.conversionRate}%`}
            icon={<Users className="h-5 w-5" />}
            trend={{ value: 5.4, isPositive: true }}
            delay={150}
          />
        </div>

        {/* Recent Quotes */}
        <div className="animate-fade-in" style={{ animationDelay: '200ms' }}>
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-xl font-semibold text-foreground">Recent Activity</h2>
            <Link
              to="/quotes"
              className="flex items-center gap-1 text-sm text-primary hover:underline group"
            >
              View all
              <ArrowRight className="h-4 w-4 group-hover:translate-x-1 transition-transform" />
            </Link>
          </div>
          <RecentQuotesTable quotes={mockRecentQuotes} />
        </div>

        {/* Quick Actions */}
        <div className="grid gap-4 sm:grid-cols-3 animate-fade-in" style={{ animationDelay: '300ms' }}>
          <Link
            to="/quote/new"
            className="card-industrial p-6 group hover:border-primary/50 hover:shadow-glow transition-all duration-300"
          >
            <div className="flex items-center gap-4">
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-primary/10 text-primary group-hover:bg-primary group-hover:text-primary-foreground transition-all duration-300">
                <Plus className="h-6 w-6" />
              </div>
              <div>
                <h3 className="font-semibold text-foreground">Create Quote</h3>
                <p className="text-sm text-muted-foreground">Upload a new 3D model</p>
              </div>
            </div>
          </Link>
          <Link
            to="/admin/materials"
            className="card-industrial p-6 group hover:border-primary/50 hover:shadow-glow transition-all duration-300"
          >
            <div className="flex items-center gap-4">
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-secondary text-muted-foreground group-hover:bg-primary/10 group-hover:text-primary transition-all duration-300">
                <Database className="h-6 w-6" />
              </div>
              <div>
                <h3 className="font-semibold text-foreground">Materials</h3>
                <p className="text-sm text-muted-foreground">Manage material library</p>
              </div>
            </div>
          </Link>
          <Link
            to="/admin/printers"
            className="card-industrial p-6 group hover:border-primary/50 hover:shadow-glow transition-all duration-300"
          >
            <div className="flex items-center gap-4">
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-secondary text-muted-foreground group-hover:bg-primary/10 group-hover:text-primary transition-all duration-300">
                <Printer className="h-6 w-6" />
              </div>
              <div>
                <h3 className="font-semibold text-foreground">Printers</h3>
                <p className="text-sm text-muted-foreground">Configure machines</p>
              </div>
            </div>
          </Link>
        </div>
      </div>
    </MainLayout>
  );
}
