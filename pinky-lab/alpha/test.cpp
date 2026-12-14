// PINKY_WIP: independent channel for offline tests only
#define NOMINMAX
#define ALPHA_TEST
#include <windows.h>
#include "driver.hpp"
#include <cstdio>
#include <map>
#include <cstdlib>
using namespace alpha;
#define CHECK(x) do {if(!(x)) {printf("Failed line %d\n",__LINE__); return 1;}}while(0)
int main(int argc,char** argv) {
    start();
    CHECK(link);
    Bone raw[31]{},sent[31]{};
    for(auto& b:raw) b.orientation={.965925826f,.258819045f,0,0};
    auto run=[&](U t,unsigned range=1,int h=1) {
        memcpy(sent,raw,sizeof raw);
        Frame frame{};
        streams[h].sample(h,range,t,raw,sent,frame);
        report(h,frame);
        return frame;
    };
    if(argc==2 && !std::strcmp(argv[1],"cycle")) {
        // PINKY_WIP: assist_calib.cycles, four periods, then 30 degrees.
        U startTime=GetTickCount64();
        while(true) {
            U now=GetTickCount64(),t=now-startTime;
            if(t>=17000) break;
            double r=t<2200 ? 0. : double((t-2200)%2500)/2500.;
            double x=std::clamp(std::min((r-.20)/.15,(.90-r)/.15),0.,1.);
            double deg=t>=12200 ? 30. : 50.*fade(x);
            double half=deg*3.141592653589793/360.;
            for(auto& b:raw) b.orientation={1,0,0,0};
            for(int i:{17,18,19,22,23,24})
                raw[i].orientation={float(std::cos(half)),float(std::sin(half)),0,0};
            run(now,1,0); run(now,1,1);
            Sleep(6);
        }
        stop();
        return 0;
    }
    if(argc==2 && !std::strcmp(argv[1],"bend")) {
        // PINKY_WIP Alpha 0.2 vectors: stdin "theta c sigma target dead level open" per line -> change in degrees.
        double v[7];
        while(scanf("%lf %lf %lf %lf %lf %lf %lf",v,v+1,v+2,v+3,v+4,v+5,v+6)==7) {
            Joint j{{1,0,0,0},{1,0,0},v[1],v[2],v[3]};
            Finger f{}; f.dead=U(v[4]); f.level=U(v[5]); f.open=U(v[6]);
            printf("%.17g\n",bend(v[0],j,f));
        }
        stop();
        return 0;
    }
    if(argc==2+2+96 && !std::strcmp(argv[1],"pose")) {
        // PINKY_WIP Alpha 0.2: grip pose until switch_ms, then open pose, until duration_ms. Per pose 4 fingers
        // (left ring, left pinky, right ring, right pinky) x 3 joints x quaternion w,x,y,z from the Python test.
        U duration=std::strtoull(argv[2],nullptr,10),change=std::strtoull(argv[3],nullptr,10);
        float q[2][4][3][4];
        for(int i=0;i<96;++i) (&q[0][0][0][0])[i]=std::strtof(argv[4+i],nullptr);
        U startTime=GetTickCount64();
        while(true) {
            U now=GetTickCount64(),t=now-startTime;
            if(t>=duration) break;
            int p=t<change?0:1;
            for(int h=0;h<2;++h) {
                for(auto& b:raw) b.orientation={1,0,0,0};
                for(int f=0;f<2;++f) for(int j=0;j<3;++j) {
                    auto* v=q[p][2*h+f][j];
                    raw[17+5*f+j].orientation={v[0],v[1],v[2],v[3]};
                }
                run(now,1,h);
            }
            Sleep(6);
        }
        stop();
        return 0;
    }
    if(argc>1) {
        for(int i=0;i<1000;++i) {
            run(GetTickCount64());
            Sleep(5);
        }
        stop();
        return 0;
    }
    CHECK(identity(1,"Roy_Right","frame_controller",2));
    CHECK(!identity(0,"Roy_Right","frame_controller",2));
    CHECK(!identity(1,"Roy_Right","frame_controller",1));
    CHECK(!identity(1,"unknown","frame_controller",2));
    CHECK(hand("right")==-1);
    struct Info { int hand,side,container; };
    std::map<U,Info> devices{{1,{0,1,3}},{2,{1,2,4}}};
    CHECK(alpha::unique(devices,2,1));
    CHECK(!alpha::unique(devices,2,0));
    devices[3]={1,2,5};
    CHECK(!alpha::unique(devices,2,1));
    devices[3]={0,1,4};
    CHECK(!alpha::unique(devices,2,1));
    auto gen=run(500).gen;
    auto same=[&](){return !memcmp(raw,sent,sizeof raw);};
    CHECK(same());
    auto& cmd=link->command.data;
    cmd.time=501; cmd.revision=1;
    auto& f=cmd.finger[1][1];
    f.gen=gen;
    for(auto& j:f.joints) j={{1,0,0,0},{1,0,0},50,1,60};
    run(501); CHECK(same());
    f.dead=25; f.open=25; f.level=50;
    run(502,0); CHECK(same());
    run(502,1,0); CHECK(same());
    auto frame=run(502);
    CHECK(std::abs(frame.delta[1]-3)<.00001);
    for(int i=0;i<31;++i) {
        if(i>=22 && i<=24) CHECK(sent[i].orientation.x>raw[i].orientation.x);
        else CHECK(!memcmp(raw+i,sent+i,sizeof(Bone)));
        CHECK(!memcmp(&raw[i].position,&sent[i].position,16));
    }
    auto good=f;
    f.joints[2].u[0]=0; run(503); CHECK(same()); f=good;
    f.joints[2].c=NAN; run(504); CHECK(same()); f=good;
    raw[24].orientation.w=0; run(505); CHECK(same());
    raw[24]=raw[23];
    for(auto& j:f.joints) j.target=120;
    f.level=100;
    CHECK(std::abs(run(506).delta[1]-10)<.00001);
    CHECK(bend(-5,f.joints[0],f)==0 && bend(130,f.joints[0],f)==0);
    f=good; cmd.revision=0; run(507); CHECK(same());
    cmd.revision=1; run(508); CHECK(!same());
    CHECK(run(905).gen!=gen && same());
    cmd.time=906; run(906); CHECK(same());
    stop();
    puts("Alpha tests passed");
}
