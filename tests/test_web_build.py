from app.web_build import WorkbenchBuild


def test_loaded_page_identifies_its_assets_and_running_service(tmp_path):
    app=tmp_path/'app'
    web=tmp_path/'web'
    app.mkdir()
    web.mkdir()
    service=app/'code.py'
    service.write_text('a')
    script=web/'app.js'
    script.write_text('A')
    (web/'index.html').write_text('<html data-build="__WORKBENCH_BUILD__"><script src="/static/app.js?v=1"></script></html>')
    running=WorkbenchBuild(tmp_path,'1.0')
    old,html=running.page()
    assert f'data-build="{old}"' in html and f'/static/app.js?build={old}' in html
    assert WorkbenchBuild(tmp_path,'1.0').page()==(old,html)
    script.write_text('B')
    new,_=running.page()
    assert new!=old
    service.write_text('b')
    assert running.page()[0]==new
    assert WorkbenchBuild(tmp_path,'1.0').page()[0]!=new
