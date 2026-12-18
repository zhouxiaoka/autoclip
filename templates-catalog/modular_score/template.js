(function () {
  'use strict';
  const {mount, path, line, group, rect, dot, repeat, bands} = window.ACComposition;
  const renderer = mount(({intro, progress, title, kicker, captions}) => {
    const chalk='#fffbec', green='#084632', gold='#ffce47';
    const arrow=path('M0 0L-42 -10L-41 14Z',gold);
    return bands(green)+line('M0 608H1080M0 76H1080M733 76V608',chalk,4)+
      line('M733 220a120 120 0 0 0 0 240',chalk,4)+
      repeat(3,i=>group('translate('+(815+i*55)+' '+(405-i*111)+') rotate(30)',line('M-25 -25L25 25M-25 25L25 -25',chalk,10)))+
      repeat(3,i=>dot(124+i*180,495-i%2*84,32,'none',gold,10))+
      group('translate(505 488) rotate(-11)',rect(0,-3,270*intro,6,gold)+group('translate('+270*intro+' 0)',arrow))+
      title(83,304,166,chalk,523,'start',true)+kicker(86,160,gold,458,'start')+
      captions({x:103,align:'start',ink:chalk,sub:gold,dx:-25,dy:0,size:86})+
      line('M95 1740H965',chalk,4)+dot(95+870*progress,1740,16,gold);
  }, true);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
