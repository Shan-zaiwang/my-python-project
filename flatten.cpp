// Unwrap regularly sampled papyrus surfaces with a free boundary. C++17.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <limits>
#include <new>
#include <stdexcept>
#include <vector>
#include <utility>

namespace {
struct Vec {
    double x = 0, y = 0;
    Vec operator+(Vec p) const {return {x+p.x, y+p.y};}
    Vec operator-(Vec p) const {return {x-p.x, y-p.y};}
    Vec operator*(double s) const {return {x*s, y*s};}
    void operator+=(Vec p) {x+=p.x; y+=p.y;}
    void operator-=(Vec p) {x-=p.x; y-=p.y;}
};
inline double dot(Vec a,Vec b) {return a.x*b.x + a.y*b.y;}
inline double det(Vec a,Vec b) {return a.x*b.y - a.y*b.x;}
inline Vec perp(Vec a) {return {a.y,-a.x};}

using Field=std::vector<Vec>;
struct Metric {
    // Gram inverse multiplied by twice the source triangle area.
    double a,b,c,area2;
    Metric() = default;
    Metric(const float* xyz,int i,int j,int k) {
        double uu=0,uv=0,vv=0;
        for(int ch=0;ch<3;ch++) {
            const double u=double(xyz[3*j+ch])-xyz[3*i+ch];
            const double v=double(xyz[3*k+ch])-xyz[3*i+ch];
            uu+=u*u; uv+=u*v; vv+=v*v;
        }
        const double disc=uu*vv-uv*uv;
        if(!(disc>1e-14*(uu+vv)*(uu+vv)) || !std::isfinite(disc))
            throw std::domain_error("degenerate triangle");
        area2=std::sqrt(disc);
        a=vv/area2; b=-uv/area2; c=uu/area2;
    }
    double squared_norm(Vec u,Vec v) const {
        return a*dot(u,u)+2*b*dot(u,v)+c*dot(v,v);
    }
};
struct Cell {
    int i;
    Metric first,second;
    Cell(const float* xyz,int p,int stride):
        i(p),first(xyz,p,p+1,p+stride),second(xyz,p+stride+1,p+stride,p+1) {}
};
struct Stats {
    double value=0, min_jac=std::numeric_limits<double>::infinity(),max_jac=0;
    void record(double *h,double area,double alpha,int trials) const {
        h[0]=value/area; h[1]=min_jac; h[2]=max_jac; h[3]=alpha; h[4]=trials;
    }
};
struct Mesh {
    int width, count, active_count=0;
    std::vector<Cell> cells;
    std::vector<uint8_t> active;
    double area=0;
    Mesh(int h,int w,const float *xyz,const uint8_t *valid): width(w),count(w*h),active(count,0) {
        auto present=[&](int i){return valid[i]&&valid[i+1]&&valid[i+w]&&valid[i+w+1];};
        size_t n=0;
        for(int y=0;y<h-1;++y)
            for(int i=y*w;i<(y+1)*w-1;++i) n+=present(i);
        if(!n) throw std::invalid_argument("no complete quads");
        cells.reserve(n);
        for(int y=0;y<h-1;++y) for(int i=y*w;i<(y+1)*w-1;++i) if(present(i)) {
            cells.emplace_back(xyz,i,w);
            const Cell& q=cells.back();
            area+=0.5*(q.first.area2+q.second.area2);
            active[i]=active[i+1]=active[i+w]=active[i+w+1]=1;
        }
        for(uint8_t m:active) active_count+=m;
    }
    template<class F> void each(F fn) const {
        for(const auto& cell:cells) {
            int i=cell.i;
            fn(cell.first,i,i+1,i+width);
            fn(cell.second,i+width+1,i+width,i+1);
        }
    }
    // E = integral of ||J||_F^2 + ||inverse(J)||_F^2 - 4 over the source surface.
    // Subtracting 4 keeps energies interpretable near an isometry.
    template<bool with_gradient>
    Stats evaluate(const Field& p,Field& g) const {
        if constexpr(with_gradient) std::fill(g.begin(),g.end(),Vec{});
        Stats out;
        each([&](const Metric& m,int i,int j,int k) {
            Vec u=p[j]-p[i],v=p[k]-p[i];
            double d=det(u,v);
            if(!(d>0)) {out.value=std::numeric_limits<double>::infinity();return;}
            double ratio=d/m.area2, inv2=1/(ratio*ratio);
            out.min_jac=std::min(ratio,out.min_jac);
            out.max_jac=std::max(ratio,out.max_jac);
            Vec mu=u*m.a+v*m.b, mv=u*m.b+v*m.c;
            double s=dot(mu,u)+dot(mv,v);
            out.value+=0.5*(s*(1+inv2)-4*m.area2);
            if constexpr(with_gradient) {
                double b=s*inv2/d;
                Vec du=mu*(1+inv2)-perp(v)*b, dv=mv*(1+inv2)+perp(u)*b;
                g[j]+=du; g[k]+=dv; g[i]-=(du+dv);
            }
        });
        return out;
    }
    // Find a directional Newton step and the first positive zero of every
    // triangle's signed area (a quadratic in the step). Limit the trial step
    // before testing actual energy. End-point areas alone can miss two flips.
    double step(const Field& p,const Field& d,double descent) const {
        double curvature=0, inv_limit=0;
        each([&](const Metric& m,int i,int j,int k) {
            Vec u=p[j]-p[i],v=p[k]-p[i], du=d[j]-d[i],dv=d[k]-d[i];
            double den=det(u,v);
            double l=(det(du,v)+det(u,dv))/den, q=det(du,dv)/den;
            double disc=l*l-4*q;
            if(disc>=0) {
                double root=std::sqrt(disc);
                double inv=(l>0 && q<0) ? -2*q/(l+root) : (root-l)*0.5;
                inv_limit=std::max(inv_limit,inv);
            }
            double a=m.area2/den, b=a*a;
            double cross=dot(du,u*m.a+v*m.b)+dot(dv,u*m.b+v*m.c);
            curvature+=m.squared_norm(du,dv)*(1+b)
                +b*(m.squared_norm(u,v)*(3*l*l-2*q)-4*cross*l);
        });
        double t=curvature>0 ? descent/curvature : 0.05;
        return inv_limit>0 ? std::min(t,0.9/inv_limit) : t;
    }
};
struct Level {
    int h,w;
    double weight;
    Field val;
    Level(int r,int c,double s):h(r),w(c),weight(s),val(r*c) {}
};
// BPX-style additive preconditioning. The restriction is exactly the
// transpose of the bilinear prolongation. Missing vertices have zero
// residual, and masking is re-applied after prolongation.
struct Pyramid {
    std::vector<Level> levels;
    Pyramid(int h,int w) {
        double weight=1;
        for(;;) {
            levels.emplace_back(h,w,weight);
            if(h<=2 && w<=2) break;
            if(h==1||w==1) weight*=2;
            h=(h+1)/2; w=(w+1)/2;
        }
    }
    template<bool restrict_values> static void transfer(Level& f,Level& c) {
        for(int y=0;y<f.h;++y) {
            int j=(y/2)*c.w;
            bool sy=(y&1) && y/2+1<c.h;
            for(int x=0;x<f.w;++x) {
                int i=y*f.w+x, a=j+x/2;
                bool sx=(x&1) && x/2+1<c.w;
                double frac=(sx?0.5:1.0)*(sy?0.5:1.0);
                if constexpr(restrict_values) {
                    auto t=f.val[i]*frac;
                    c.val[a]+=t;
                    if(sx)c.val[a+1]+=t;
                    if(sy)c.val[a+c.w]+=t;
                    if(sx&&sy)c.val[a+c.w+1]+=t;
                } else {
                    auto t=c.val[a];
                    if(sx)t+=c.val[a+1];
                    if(sy)t+=c.val[a+c.w];
                    if(sx&&sy)t+=c.val[a+c.w+1];
                    f.val[i]=f.val[i]*f.weight+t*frac;
                }
            }
        }
    }
    Field& apply(const Field& g,const Mesh& mesh) {
        levels.front().val=g;
        for(size_t l=1;l<levels.size();++l) {
            auto& v=levels[l].val;
            std::fill(v.begin(),v.end(),Vec{});
            transfer<true>(levels[l-1],levels[l]);
        }
        for(auto& v:levels.back().val)v=v*levels.back().weight;
        for(size_t l=levels.size()-1;l>0;--l)transfer<false>(levels[l-1],levels[l]);
        Field& z=levels.front().val;
        Vec mean;
        for(int i=0;i<mesh.count;++i) if(mesh.active[i]) mean+=z[i];
        mean=mean*(1.0/mesh.active_count);
        for(int i=0;i<mesh.count;++i) z[i]=mesh.active[i]?z[i]-mean:Vec{};
        return z;
    }
};
// Give badly conditioned triangles a common translation in the global
// update. Recover individual vertex motion with small local Newton solves.
struct Groups {
    struct Fan {
        struct Edge {Metric m; int j,k;};
        int i, n=0;
        Edge edges[6];
    };
    struct Edge {double q, s, a2, c; Vec r, n;};
    struct Bucket {int first, end;};
    std::vector<Fan> stars;
    std::vector<Bucket> buckets;

    Groups(const Mesh& mesh, const Field& p) {
        std::vector<int> parent(mesh.count,-1),rank(mesh.count,0);
        auto root=[&](int i) {
            while(parent[i]!=i) {
                parent[i]=parent[parent[i]];
                i=parent[i];
            }
            return i;
        };
        auto join=[&](int i,int j) {
            if(parent[i]<0)parent[i]=i;
            if(parent[j]<0)parent[j]=j;
            i=root(i); j=root(j);
            if(i==j)return;
            if(rank[i]<rank[j])std::swap(i,j);
            parent[j]=i;
            if(rank[i]==rank[j])++rank[i];
        };
        // Only a sparse set of stiff elements needs this treatment. Avoid
        // freezing a dense uniform shear or a globally mis-scaled input.
        // Rank the severity relative to the overall area ratio. A strict
        // cutoff leaves ties together, including a perfectly regular grid.
        double uv_area2=0;
        mesh.each([&](const Metric&,int i,int j,int k) {
            uv_area2+=det(p[j]-p[i],p[k]-p[i]);
        });
        const double avg=uv_area2/(2*mesh.area);
        if (!(avg>0 && std::isfinite(avg))) return;
        auto severity=[&](const Metric& m,int i,int j,int k) {
            double ratio=det(p[j]-p[i],p[k]-p[i])/(avg*m.area2);
            return std::max({(m.a+m.c)/2.7,ratio/1.92,0.51/ratio});
        };
        {
            std::vector<double> candidates;
            mesh.each([&](const Metric& m,int i,int j,int k) {
                double s=severity(m,i,j,k);
                if(s>1)candidates.push_back(s);
            });
            if(candidates.empty()) return;
            // At most one selected triangle per ten source cells. Small
            // patches are allowed one. Each triangle touches three stars.
            auto cap=std::max<size_t>(1,mesh.cells.size()/10);
            double cutoff=1;
            if(candidates.size()>cap){
                auto pivot=candidates.end()-1-cap;
                std::nth_element(candidates.begin(),pivot,candidates.end());
                cutoff=*pivot;
            }
            mesh.each([&](const Metric& m,int i,int j,int k) {
                if(severity(m,i,j,k)>cutoff) {
                    join(i,j);join(i,k);
                }
            });
        }
        std::vector<std::pair<int,int>> selected;
        for(int i=0;i<mesh.count;++i)if(parent[i]>=0)selected.emplace_back(root(i),i);
        if(selected.empty())return;
        std::sort(selected.begin(),selected.end());
        stars.reserve(selected.size());
        for(size_t k=0;k<selected.size();++k) {
            int i=selected[k].second;
            if(!k||selected[k-1].first!=selected[k].first)
                buckets.push_back({int(k),int(k)});
            buckets.back().end++;
            stars.emplace_back();
            stars.back().i=i;
            parent[i]=int(k);
        }
        auto add=[&](int i,int j,int k,const Metric&m) {
            if(parent[i]>=0) {
                auto& f=stars[parent[i]];
                if(f.n>=6)throw std::logic_error("invalid quad adjacency");
                f.edges[f.n++]={m,j,k};
            }
        };
        mesh.each([&](Metric m,int i,int j,int k) {
            if(parent[i]<0&&parent[j]<0&&parent[k]<0)return;
            add(i,j,k,m);
            auto n=m;
            n.a=m.c;n.b=-m.c-m.b;n.c=m.a+2*m.b+m.c;
            add(j,k,i,n);
            n.a=m.a+2*m.b+m.c;n.b=-m.a-m.b;n.c=m.a;
            add(k,i,j,n);
        });
    }
    void project(Field& f) const {
        for(const auto& b:buckets) {
            Vec v;
            for(int j=b.first;j<b.end;++j)v+=f[stars[j].i];
            v=v*(1.0/(b.end-b.first));
            for(int j=b.first;j<b.end;++j) f[stars[j].i]=v;
        }
    }
    static void move(const Fan& fan,Field& p) {
        Edge fan_data[6];
        Vec g;
        double xx=0,xy=0,yy=0,prior=0;
        for(int l=0;l<fan.n;++l) {
            const auto& e=fan.edges[l];
            const Metric& m=e.m;
            Vec u=p[e.j]-p[fan.i],v=p[e.k]-p[fan.i];
            double s=m.squared_norm(u,v),q=det(u,v),c=m.a+2*m.b+m.c;
            double w=(m.area2/q)*(m.area2/q);
            Vec r=u*(-m.a-m.b)+v*(-m.b-m.c),n=perp(u-v);
            fan_data[l]={q,s,m.area2*m.area2,c,r,n};
            g+=r*(1+w)-n*(s*w/q);
            double d=c*(1+w), a=-2*w/q, b=3*w*s/(q*q);
            xx+=d+2*a*r.x*n.x+b*n.x*n.x;
            xy+=a*(r.x*n.y+r.y*n.x)+b*n.x*n.y;
            yy+=d+2*a*r.y*n.y+b*n.y*n.y;
            prior+=s*(1+w);
        }
        // The local Hessian can be indefinite. Damp its smallest
        // eigenvalue, limit the step before the first inverted face and
        // require sufficient decrease on the entire incident fan.
        double least=0.5*(xx+yy-std::hypot(xx-yy,2*xy));
        double shift=std::max(0.,1e-4*(std::abs(xx)+std::abs(yy))-least);
        xx+=shift;yy+=shift;
        if(!(xx*yy>xy*xy))return;
        Vec step=Vec{xy*g.y-yy*g.x,xy*g.x-xx*g.y}*(1/(xx*yy-xy*xy));
        double inv_lim=0, descent=-dot(step,g);
        if(!(descent>1e-16*prior))return;
        for(int l=0;l<fan.n;++l) {
            const auto& f=fan_data[l];
            inv_lim=std::max(inv_lim,-dot(step,f.n)/f.q);
        }
        double t=inv_lim>0.85?0.85/inv_lim:1;
        for(int tries=0;tries<12;++tries,t*=0.5) {
            Vec d=step*t;
            double after=0;
            for(int l=0;l<fan.n;++l) {
                const auto& f=fan_data[l];
                double q=f.q+dot(f.n,d);
                if(!(q>0)) {after=std::numeric_limits<double>::infinity();break;}
                after+=(f.s+2*dot(f.r,d)+f.c*dot(d,d))*(1+f.a2/(q*q));
            }
            if(after<prior-0.0002*t*descent) {p[fan.i]+=d;break;}
        }
    }
    void relax(Field& p) const {
        for(auto& fan:stars)move(fan,p);
        for(auto it=stars.rbegin();it!=stars.rend();++it)move(*it,p);
    }
};

int solve(const Mesh& mesh,int h,Field& uv,int max_steps,double tol,double *history) {
    Field g(mesh.count), previous(mesh.count), d(mesh.count), trial(mesh.count);
    Pyramid pre(h,mesh.width);
    Stats st=mesh.evaluate<true>(uv,g);
    if(!std::isfinite(st.value))return -4;
    st.record(history,mesh.area,0,0);
    if(!max_steps || st.value<=1e-13*mesh.area)return 0;
    Groups group(mesh,uv);
    double prev_gz=0;
    int done=0;
    for(int it=0;it<max_steps;++it) {
        if(st.value<=1e-13*mesh.area) break;
        group.project(g);
        Field& z=pre.apply(g,mesh);
        group.project(z);
        double gz=0,oldz=0,gd=0;
        for(int i=0;i<mesh.count;++i) {
            gz+=dot(g[i],z[i]); oldz+=dot(previous[i],z[i]); gd+=dot(g[i],d[i]);
        }
        if(!std::isfinite(gz)||gz< -1e-23*mesh.area)return -5;
        if(gz<=1e-23*mesh.area) {
            group.relax(uv);
            Stats next=mesh.evaluate<true>(uv,g);
            if(!std::isfinite(next.value))return -5;
            next.record(history+5*(++done),mesh.area,0,0);
            if(st.value-next.value<=tol*st.value)break;
            st=next; prev_gz=0; continue;
        }
        double beta=prev_gz>0 ? std::max(0.,(gz-oldz)/prev_gz):0.;
        if(beta*gd>0.85*gz || beta>4)beta=0;
        for(int i=0;i<mesh.count;++i)d[i]=d[i]*beta-z[i];
        double descent=gz-beta*gd, alpha=mesh.step(uv,d,descent);
        if(!(alpha>0 && std::isfinite(alpha)))return -5;
        int tries=0;
        Stats test;
        for(;tries<33;++tries) {
            for(int i=0;i<mesh.count;++i)trial[i]=uv[i]+d[i]*alpha;
            test=mesh.evaluate<false>(trial,g);
            if(std::isfinite(test.value) && test.value<=st.value-0.0001*alpha*descent)break;
            alpha*=0.5;
        }
        if(tries==33)return -6;
        uv.swap(trial);
        group.relax(uv);
        previous.swap(g);
        test=mesh.evaluate<true>(uv,g);
        if(!std::isfinite(test.value))return -5;
        double reduction=st.value-test.value;
        ++done;
        test.record(history+5*done,mesh.area,alpha,tries+1);
        if(reduction<=tol*st.value || done==max_steps)break;
        prev_gz=gz;
        st=test;
    }
    return done;
}

template<class Fn>
int guard(int h,int w,Fn f) noexcept {
    if(h<2 || w<2 || int64_t(h)*w>50000000) return -1;
    try {return f();}
    catch (const std::invalid_argument&) {return -2;}
    catch (const std::domain_error&) {return -3;}
    catch (const std::bad_alloc&) {return -7;}
    catch (...) {return -8;}
}
Field load_uv(const double* uv,int n) {
    Field v(n);
    for(int i=0;i<n;++i)v[i]={uv[2*i],uv[2*i+1]};
    return v;
}
void write_uv(double* uv,const Field& v) {
    for(size_t i=0;i<v.size();++i) {uv[2*i]=v[i].x;uv[2*i+1]=v[i].y;}
}
} // namespace

extern "C" int papyrus_solve(int h,int w,const float *xyz,const uint8_t *valid,
                             double *uv,int max_steps,double tol,double *history) noexcept {
    return guard(h,w,[&](){
        if(!xyz||!uv||!valid||!history||max_steps<0||max_steps>10000||!(tol>=0 && tol<1))return -1;
        Mesh mesh(h,w,xyz,valid);
        Field p=load_uv(uv,h*w);
        int steps=solve(mesh,h,p,max_steps,tol,history);
        if(steps>=0)write_uv(uv,p);
        return steps;
    });
}
extern "C" int papyrus_evaluate(int h,int w,const float* xyz,const uint8_t* valid,
                                const double* uv,double *grad,double *val) noexcept {
    return guard(h,w,[&](){
        if(!xyz||!uv||!valid||!grad||!val)return -1;
        Mesh mesh(h,w,xyz,valid);
        Field g(h*w);
        Stats st=mesh.evaluate<true>(load_uv(uv,h*w),g);
        if(!std::isfinite(st.value))return -4;
        *val=st.value;
        write_uv(grad,g);
        return 0;
    });
}
