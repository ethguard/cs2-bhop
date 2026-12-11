#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <numeric>
#include <vector>
using V=std::array<double,3>;
static V sub(V a,V b){return {a[0]-b[0],a[1]-b[1],a[2]-b[2]};}
static V add(V a,V b){return {a[0]+b[0],a[1]+b[1],a[2]+b[2]};}
static V mul(V a,double s){return {a[0]*s,a[1]*s,a[2]*s};}
static double dot(V a,V b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];}
static V cross(V a,V b){return {a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]};}
static bool finite(V a){for(double x:a)if(!std::isfinite(x)||std::abs(x)>=1e8)return false;return true;}
struct Tri{V a,b,c,lo,hi;};
struct Node{V lo,hi;int left=-1,right=-1;uint32_t first=0,count=0;};
struct Result{int valid=0,hit=0,solid=0,tests=0;double fraction=1;V end{},normal{};};
struct World{
 std::vector<Tri>tri;std::vector<uint32_t>ids;std::vector<Node>nodes;
 int build(uint32_t first,uint32_t count){Node n;n.lo={1e30,1e30,1e30};n.hi={-1e30,-1e30,-1e30};
  for(uint32_t j=first;j<first+count;++j)for(int k=0;k<3;++k){n.lo[k]=std::min(n.lo[k],tri[ids[j]].lo[k]);n.hi[k]=std::max(n.hi[k],tri[ids[j]].hi[k]);}
  int i=(int)nodes.size();nodes.push_back(n);if(count<=8){nodes[i].first=first;nodes[i].count=count;return i;}
  int axis=0;for(int k=1;k<3;++k)if(n.hi[k]-n.lo[k]>n.hi[axis]-n.lo[axis])axis=k;uint32_t mid=first+count/2;
  std::nth_element(ids.begin()+first,ids.begin()+mid,ids.begin()+first+count,[&](uint32_t a,uint32_t b){return tri[a].lo[axis]+tri[a].hi[axis]<tri[b].lo[axis]+tri[b].hi[axis];});
  int left=build(first,mid-first),right=build(mid,first+count-mid);nodes[i].left=left;nodes[i].right=right;return i;
 }
};
static bool box(V s,V d,V e,const Node&n,double limit){double a=0,b=limit;for(int k=0;k<3;++k){double low=n.lo[k]-e[k],high=n.hi[k]+e[k];if(std::abs(d[k])<1e-8){if(s[k]<low-1e-8||s[k]>high+1e-8)return false;}else{double t0=(low-s[k])/d[k],t1=(high-s[k])/d[k];if(t0>t1)std::swap(t0,t1);a=std::max(a,t0);b=std::min(b,t1);if(a>b+1e-8)return false;}}return true;}
static bool sweep(V s,V d,V e,const Tri&t,double&fraction,V&normal,bool&inside){
 V edges[3]={sub(t.b,t.a),sub(t.c,t.b),sub(t.a,t.c)},basis[3]={{1,0,0},{0,1,0},{0,0,1}},axes[13];axes[0]=cross(edges[0],sub(t.c,t.a));for(int k=0;k<3;++k)axes[k+1]=basis[k];int index=4;for(auto edge:edges)for(auto axis:basis)axes[index++]=cross(edge,axis);
 double enter=-1e30,leave=1e30;inside=true;normal={0,0,0};
 for(auto axis:axes){double length=std::sqrt(dot(axis,axis));if(length<1e-8)continue;axis=mul(axis,1/length);double v0=dot(t.a,axis),v1=dot(t.b,axis),v2=dot(t.c,axis),r=e[0]*std::abs(axis[0])+e[1]*std::abs(axis[1])+e[2]*std::abs(axis[2]),p=dot(s,axis),speed=dot(d,axis),low=std::min({v0,v1,v2})-r,high=std::max({v0,v1,v2})+r;
  inside=inside&&p>low+1e-8&&p<high-1e-8;if(std::abs(speed)<1e-8){if(p<low-1e-8||p>high+1e-8)return false;if(r>1e-8&&(p<=low+1e-8||p>=high-1e-8))return false;continue;}
  double a=(low-p)/speed,b=(high-p)/speed;V n=mul(axis,speed>0?-1.:1.);if(a>b)std::swap(a,b);if(a>enter+1e-8){enter=a;normal=n;}leave=std::min(leave,b);if(enter>leave+1e-8)return false;
 }
 if(leave<-1e-8||enter>1+1e-8||(enter<-1e-8&&leave<=1e-8&&!inside))return false;fraction=std::max(0.,std::min(1.,enter));return true;
}
extern "C" __declspec(dllexport) void* vc_create(const float*data,uint32_t count){try{
 if(!data||!count||count>4000000)return nullptr;auto w=new World();w->tri.reserve(count);
 for(uint32_t i=0;i<count;++i){Tri t;for(int k=0;k<3;++k){t.a[k]=data[i*9+k];t.b[k]=data[i*9+3+k];t.c[k]=data[i*9+6+k];t.lo[k]=std::min({t.a[k],t.b[k],t.c[k]});t.hi[k]=std::max({t.a[k],t.b[k],t.c[k]});}if(!finite(t.a)||!finite(t.b)||!finite(t.c)){delete w;return nullptr;}auto n=cross(sub(t.b,t.a),sub(t.c,t.a));if(dot(n,n)>=1e-16)w->tri.push_back(t);}
 if(w->tri.empty()){delete w;return nullptr;}w->ids.resize(w->tri.size());std::iota(w->ids.begin(),w->ids.end(),0);w->build(0,(uint32_t)w->tri.size());return w;
 }catch(...){return nullptr;}}
extern "C" __declspec(dllexport) void vc_destroy(void*p){delete static_cast<World*>(p);}
extern "C" __declspec(dllexport) int vc_trace(void*p,const double*start,const double*end,const double*mins,const double*maxs,double ms,uint32_t maxTests,Result*out){try{
 if(!p||!out)return 0;*out=Result{};V a{start[0],start[1],start[2]},b{end[0],end[1],end[2]},low{mins[0],mins[1],mins[2]},high{maxs[0],maxs[1],maxs[2]};if(!finite(a)||!finite(b)||!finite(low)||!finite(high)||!std::isfinite(ms)||ms<=0||!maxTests)return 0;for(int k=0;k<3;++k)if(low[k]>high[k])return 0;
 auto&w=*static_cast<World*>(p);V s=add(a,mul(add(low,high),.5)),d=sub(b,a),e=mul(sub(high,low),.5);auto deadline=std::chrono::steady_clock::now()+std::chrono::duration<double,std::milli>(ms);std::vector<int>stack{0};int visits=0;
 while(!stack.empty()){int i=stack.back();stack.pop_back();if((++visits&15)==0&&std::chrono::steady_clock::now()>deadline)return 0;auto&n=w.nodes[i];if(!box(s,d,e,n,out->fraction))continue;if(n.count){for(uint32_t j=n.first;j<n.first+n.count;++j){if(out->tests>=(int)maxTests||std::chrono::steady_clock::now()>deadline)return 0;++out->tests;double f;V normal;bool solid;if(sweep(s,d,e,w.tri[w.ids[j]],f,normal,solid)&&f<=out->fraction+1e-8){if(!out->hit||f<out->fraction-1e-8||solid||normal[2]>out->normal[2]){out->fraction=f;out->normal=normal;}out->hit=1;out->solid|=solid;}}}else{stack.push_back(n.left);stack.push_back(n.right);}}
 out->end=add(a,mul(d,out->fraction));out->valid=1;return 1;
 }catch(...){return 0;}}
