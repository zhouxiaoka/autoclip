(function () {
  'use strict';
  const {mount, path, group, repeat, wash} = window.ACComposition;
  const renderer = mount(({intro, beat, title, captions}) => {
    const spark='#ffdd3d';
    const rays=repeat(32,i=>group('rotate('+(i*11.25)+')',
      path('M-11 -1200L0 '+(-704-i%3*88-150*intro)+'L11 -1200Z',spark)));
    return wash('#161325')+group('translate(540 834)',rays,.78)+
      title(529,360,202,spark,827,'middle',true)+
      group('translate('+(52*(1-beat))+' 0)',path('M0 1290H1018L920 1518H0Z','#15101c')+
        path('M1030 1290H1070L972 1518H932Z',spark))+
      captions({ink:spark,sub:'#fff',size:82,x:88,align:'start',width:802,dx:37,dy:0});
  }, false);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
