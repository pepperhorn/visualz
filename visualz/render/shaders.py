"""GLSL ES 1.00, fixed loops, at most two texture reads per mode fragment."""

HEADER = """precision mediump float;
varying vec2 uv;
uniform float time, bass, mid, treble, level, beat, amount, progress, transition, quality, zoom, intensity;
uniform vec2 resolution;
uniform sampler2D source, previous, waveform;
uniform float has_source;
vec3 rainbow(float n){return .5+.5*cos(n+vec3(0.,2.1,4.2));}
"""

BODIES = {
    "plasma": """vec2 p=(uv-.5)*8.; float v=sin(p.x+time)+sin(p.y-time*.7)
 +sin(length(p)*(2.+bass)+time*.4); vec3 c=rainbow(v+time*.13+treble);""",
    "pixel-eye": """vec2 p=floor(uv*vec2(96.,54.))/vec2(96.,54.);
 float hills=.28+.06*sin(p.x*12.+time*.13)+.03*sin(p.x*29.-time*.1);
 vec3 c=mix(vec3(.04,.01,.16),vec3(.9,.15,.4),p.y);
 if(p.y<hills)c=vec3(.03,.3,.22)*(1.+bass);
 float cloud=sin(p.x*19.+time*.1)+cos(p.y*34.);if(p.y>.7&&cloud>1.3)c=vec3(.7,.4,.9);
 vec2 e=(p-vec2(.5,.52))*vec2(1.,2.3);float r=length(e);
 if(r<.18+beat*.015)c=vec3(.95);if(r<.09)c=rainbow(atan(e.y,e.x)*3.+time+treble);
 if(r<.035+level*.01)c=vec3(.01);""",
    "kaleido": """vec2 p=uv-.5;float a=atan(p.y,p.x);float r=length(p);
 a=abs(mod(a+time*.03,1.0472)-.5236);vec2 q=vec2(cos(a),sin(a))*r*2.;
 vec3 c=rainbow(sin(q.x*20.+time)+cos(q.y*(18.+bass*5.)-time)+r*9.+treble);
 if(has_source>.5)c=texture2D(source,fract(q+time*.01)).rgb;""",
    "prism": """vec2 p=(uv-.5)*10.;p.x+=p.y*.577;
 vec2 f=fract(p);float edge=min(min(f.x,1.-f.x),min(f.y,1.-f.y));
 float ray=pow(max(0.,sin(atan(p.y,p.x)*6.+time*.2)),12.);
 vec3 c=rainbow(length(p)-time*.5+treble)*(.03+(1.-smoothstep(0.,.08,edge))*(.5+bass)+ray*(.3+mid));""",
    "liquid": """vec2 p=(uv-.5)*5.;float v=0.;
 for(int i=0;i<6;i++){if(float(i)>2.+quality*3.)break;float f=float(i);vec2 b=vec2(sin(time*.13+f*1.7),cos(time*.17+f*2.3))*2.;
 v+=(.14+bass*.05)/max(.06,length(p-b));}
 vec3 c=rainbow(v*5.+time*.12+treble)*(.4+.6*sin(v*7.)*sin(v*7.));""",
    "opart": """vec2 p=(uv-.5)*9.;float bend=sin(p.y*2.+time*.3)*(1.+bass);
 float stripes=sin((length(p+vec2(bend,0.))+sin(p.x+time*.2)*.2)*(18.+mid*8.));
 vec3 c=mix(vec3(.015),vec3(1.,.95,1.-treble*.4),smoothstep(-.1,.1,stripes));""",
    "chromascope": """vec3 trail=texture2D(previous,vec2(uv.x,1.-uv.y)).rgb*.95;
 float wave=texture2D(waveform,vec2(uv.x,.25)).r;
 vec3 c=trail+rainbow(time*.1+treble)*.002*(.5+.5*sin(length(uv-.5)*22.-time+wave*level));""",
    "gallery": """vec2 q=uv;float warp=amount*amount*(.03+.22*level);
 q+=warp*vec2(sin(uv.y*12.+time),cos(uv.x*13.-time*.8));
 q=(q-.5)*(1.-amount*.04*sin(time*.4))+.5;
 q=mix(q,abs(fract((q-.5)*3.)*2.-1.),amount*amount*.8);
 vec2 oldq=q;
 if(transition<.5){q+=sin(q.yx*10.+time)*.15*(1.-progress);oldq+=sin(q.yx*9.-time)*progress*.15;}
 else if(transition<1.5){q.x+=floor(q.y*40.)*.017*(1.-progress);oldq.x+=progress*sin(q.y*60.)*.2;}
 else if(transition<2.5){vec2 p=q-.5;float a=abs(mod(atan(p.y,p.x),1.047)-.523);q=mix(q,vec2(cos(a),sin(a))*length(p)+.5,1.-progress);}
 vec3 incoming=texture2D(source,clamp(q,0.,1.)).rgb;
 vec3 outgoing=texture2D(previous,clamp(vec2(oldq.x,1.-oldq.y),0.,1.)).rgb;
 float blend=progress;
 if(transition>2.5&&transition<3.5)blend=smoothstep(dot(incoming,vec3(.3,.59,.11))-.12,dot(incoming,vec3(.3,.59,.11))+.12,progress*1.24-.12);
 vec3 c=mix(outgoing,incoming,blend);
 if(transition>3.5)c+=outgoing*(1.-progress)*progress*.5;
 c=mix(c,c*rainbow(time*.1+uv.x*2.+treble)*1.8,amount*.7);
 c=mix(c,outgoing,amount*.18*progress);
 if(has_source<.5)c=rainbow(sin(uv.x*9.+time)+cos(uv.y*8.-time*.7));""",
}


def fragment(name):
    return (
        HEADER
        + "void main(){vec2 coord=(uv-.5)/zoom+.5;"
        + BODIES[name].replace("uv", "coord")
        + "c*=intensity*(1.+beat*.15);gl_FragColor=vec4(c,1.);}"
    )


POST = """precision mediump float;varying vec2 uv;
uniform sampler2D image, other, palette;
uniform vec2 output_size;
uniform float fade, pixel, depth, dither, brightness, contrast, saturation, blackout;
uniform float style, dot_size, angle, shape, ink_style, palette_count;
uniform vec3 ink, paper;
float screen(vec2 p,float a,float value){float cs=cos(a),sn=sin(a);
 vec2 q=fract(mat2(cs,-sn,sn,cs)*p/dot_size)-.5;
 float distance=length(q)*1.4142;
 if(shape>.5&&shape<1.5)distance=abs(q.y)*2.;if(shape>1.5)distance=abs(q.x)+abs(q.y);
 return 1.-smoothstep(sqrt(max(0.,value))-.04,sqrt(max(0.,value))+.04,distance);}
void main(){vec2 q=uv;if(style<1.5&&pixel>1.)q=(floor(uv*output_size/pixel)+.5)*pixel/output_size;
 vec3 c=mix(texture2D(other,q).rgb,texture2D(image,q).rgb,fade);
 c=mix(vec3(dot(c,vec3(.3,.59,.11))),c,saturation);c=(c-.5)*contrast+.5;c*=brightness;
 float lum=clamp(dot(c,vec3(.3,.59,.11)),0.,1.);
 if(depth>0.){float noise=(mod(gl_FragCoord.x,2.)+mod(gl_FragCoord.y,2.)*2.-1.5)/depth*dither;
 float value=floor(clamp(lum+noise,0.,1.)*(depth-1.)+.5)/(depth-1.);
 c=texture2D(palette,vec2((value*(palette_count-1.)+.5)/palette_count,.5)).rgb;}
 if(style>1.5){vec2 p=uv*output_size;float mask=screen(p,angle,1.-lum);
 if(ink_style<.5)c=mix(paper,ink,mask);
 else if(ink_style<1.5)c=mix(texture2D(palette,vec2(.99,.5)).rgb,texture2D(palette,vec2(.01,.5)).rgb,mask);
 else {vec3 sub=1.-clamp(c,0.,1.);float k=min(sub.r,min(sub.g,sub.b));
 sub=(sub-vec3(k))/max(.001,1.-k);
 c=(1.-vec3(screen(p,angle,sub.r),screen(p,angle+.5236,sub.g),screen(p,angle+1.0472,sub.b)))*(1.-screen(p,angle+.7854,k));}}
 gl_FragColor=vec4(clamp(c,0.,1.)*(1.-blackout),1.);}
"""
