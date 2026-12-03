import importlib.util
from pathlib import Path
import unittest
import sys

path=Path(__file__).resolve().parents[1]/'prepare_ui.py'
spec=importlib.util.spec_from_file_location('prepare_game_monitor',path)
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class PrepareTests(unittest.TestCase):
    def test_default_entry_targets_radar_and_accepts_an_already_migrated_route(self):
        old='location = /dashboard/game-monitor/ { rewrite ^ /dashboard/game-monitor/index.html last; }'
        result=module.default_entry(old)
        self.assertIn('/dashboard/game-monitor/operations.html last;',result)
        self.assertEqual(module.default_entry(result),result)
        with self.assertRaisesRegex(ValueError,'default_entry_route_drift'):
            module.default_entry(old+'\n'+old)

    def test_new_route_inherits_auth_instead_of_opening_public_access(self):
        old='location = /dashboard/game-monitor/index.html {\n auth_request /__auth;\n alias /old/index.html;\n add_header X-Frame-Options SAMEORIGIN;\n}'
        result=module.route(old,'/dashboard/game-monitor/index.html','/dashboard/game-monitor/operations.html','/new/operations.html')
        self.assertIn('auth_request /__auth;',result)
        self.assertIn('X-Frame-Options SAMEORIGIN',result)
        self.assertIn('alias /new/operations.html;',result)
        self.assertNotIn('alias /old/index.html;',result)

    def test_ambiguous_route_is_rejected(self):
        with self.assertRaisesRegex(ValueError,'ambiguous_existing_route'):
            module.route('location = /x {\n alias /a;\n alias /b;\n}','/x','/new','/c')

    def test_older_install_acquires_the_authenticated_news_status_route_once(self):
        template='/dashboard/game-monitor/intelligence.status.json'
        status='/dashboard/game-monitor/seo-news.status.json'
        source=f'location = {template} {{\n auth_request /__auth;\n alias /data/intelligence.status.json;\n}}'
        required={template:source,'/dashboard/game-monitor/intelligence.json':'existing data route'}
        result=module.ensure_news_status_route(source,required)
        self.assertIn(f'location = {status} {{\n auth_request /__auth;',result)
        self.assertIn('alias /var/lib/fs-boss-workspaces/public/seo-news.status.json;',result)
        self.assertEqual(module.ensure_news_status_route(result,{**required,status:result}),result)
        with self.assertRaisesRegex(ValueError,'json_route_template_unavailable'):
            module.ensure_news_status_route(source,{})

    def test_legacy_assets_are_not_in_new_release_inventory(self):
        rows=module.current_assets({'game-monitor/index.html':'a','game-monitor/daily.js':'b','game-monitor/assets/tool.jpg':'c','management/index.html':'d'})
        self.assertEqual(rows,{'game-monitor/index.html':'a','management/index.html':'d'})

    def test_retired_routes_removed_without_touching_new_or_shared_routes(self):
        block=lambda path:'location = '+path+' {\n alias /a;\n}'
        retired=['daily.json','fs-integration.js','assets/tool.jpg']
        paths=['/dashboard/game-monitor/'+name for name in retired]
        shared=['intelligence.json','intelligence.status.json','seo-news.json','seo-news.status.json']
        retained=['/dashboard/game-monitor/',module.OLD_ROUTE,module.NEW_ROUTE,'/dashboard/management/index.html',
                  *['/dashboard/game-monitor/'+name for name in shared]]
        result=module.retire_routes('\n'.join(map(block,paths+retained)),'new')
        for path in paths:
            self.assertNotIn(block(path),result)
        for path in retained:
            self.assertIn(block(path),result)
        self.assertEqual(module.retire_routes(result,'new'),result)
        old=block('/dashboard/workspace-assets/old/game-monitor/daily.js')
        current=block('/dashboard/workspace-assets/new/game-monitor/assets/index.html')
        self.assertEqual(module.retire_routes(old+'\n'+current,'new'),old+'\n')

    def test_rebuilt_manifest_has_one_latest_row_for_existing_operations_asset(self):
        rows=module.asset_rows({'game-monitor/index.html':'a'*64,'game-monitor/operations.html':'b'*64},Path('/static'),'version-new')
        self.assertEqual(len(rows),2)
        operations=[r for r in rows if r['candidate']=='assets/game-monitor/operations.html']
        self.assertEqual(len(operations),1)
        self.assertEqual(operations[0]['sha256'],'b'*64)

    def test_existing_route_parser_preserves_crlf_blocks(self):
        source=Path(__file__).resolve().parents[4]/'releases/fs-dashboard/game-monitor-autopublish-20261022/source'
        sys.path.insert(0,str(source))
        spec=importlib.util.spec_from_file_location('existing_publication',source/'publication.py')
        publication=importlib.util.module_from_spec(spec);spec.loader.exec_module(publication)
        block='location = /dashboard/game-monitor/index.html {\r\n    alias /static/index.html;\r\n}'
        self.assertEqual(publication.blocks(block)['/dashboard/game-monitor/index.html'],block)

    def test_only_authorized_retired_units_leave_protection(self):
        source=Path(__file__).resolve().parents[4]/'releases/fs-dashboard/game-monitor-autopublish-20261022/source'
        sys.path.insert(0,str(source))
        spec=importlib.util.spec_from_file_location('publication_retirement',source/'publication.py')
        publication=importlib.util.module_from_spec(spec);spec.loader.exec_module(publication)
        paths=['/etc/systemd/system/fs-boss-game-monitor.timer','/etc/systemd/system/fs-boss-game-monitor.service','/etc/systemd/system/fs-game-intelligence.timer','/etc/systemd/system/fs-hermes-ops-bridge.service']
        self.assertEqual(publication.retained_protection([{'path':p} for p in paths]),set(paths[2:]))


if __name__=='__main__':unittest.main()
