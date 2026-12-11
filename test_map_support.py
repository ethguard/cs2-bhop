import sys,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parent/'engine'))
from map_feed import normalize_map_name
from map_locator import locate_map,physics_resource
from map_collision_import import player_collision

class MapTests(unittest.TestCase):
    def test_solid_sound_blockers_are_ground_but_sound_only_is_not(self):
        self.assertTrue(player_collision({'CollisionGroup':'ConditionallySolid','InteractAs':['solid','blocksound','blocklos','blocklight']}))
        self.assertFalse(player_collision({'CollisionGroup':'ConditionallySolid','InteractAs':['blocksound']}))
        for tag in ['navclip','water','sky','csgo_grenadeclip']:
            self.assertFalse(player_collision({'CollisionGroup':'ConditionallySolid','InteractAs':[tag]}))
        self.assertFalse(player_collision({'CollisionGroup':'COLLISION_GROUP_DEBRIS_BLOCK_PROJECTILE'}))

    def test_player_exclusion_and_unknowns(self):
        self.assertFalse(player_collision({'CollisionGroup':'Default','InteractExclude':['player']}))
        self.assertTrue(player_collision({'CollisionGroup':'Default'}))
        with self.assertRaisesRegex(ValueError,'futuretag'):
            player_collision({'CollisionGroup':'ConditionallySolid','InteractAs':['futuretag']})

    def test_map_names_are_safe_and_workshop_supported(self):
        self.assertEqual(normalize_map_name('maps/DE_NUKE.vpk'),'de_nuke')
        self.assertEqual(normalize_map_name('workshop/123/bhop-map'),'workshop/123/bhop-map')
        for name in ['../de_nuke','C:/maps/de_nuke','workshop/../de_nuke','workshop/123/../../x',None]:
            self.assertIsNone(normalize_map_name(name))

    def test_official_workshop_and_ambiguous_lookup(self):
        with tempfile.TemporaryDirectory() as folder:
            game=Path(folder)/'steamapps/common/CS2/game/csgo'
            (game/'maps').mkdir(parents=True)
            official=game/'maps/de_nuke.vpk';official.touch()
            self.assertEqual(locate_map(game,'de_nuke'),official)
            workshop=game.parents[3]/'workshop/content/730'
            first=workshop/'123/bhop-test.vpk';first.parent.mkdir(parents=True);first.touch()
            self.assertEqual(locate_map(game,'workshop/123/bhop-test'),first.resolve())
            self.assertEqual(locate_map(game,'bhop-test'),first.resolve())
            second=workshop/'456/bhop-test.vpk';second.parent.mkdir(parents=True);second.touch()
            with self.assertRaisesRegex(ValueError,'Ambiguous'):locate_map(game,'bhop-test')

    def test_physics_path_discovery_and_ambiguity(self):
        archive=SimpleNamespace(entries={'maps/custom/world_physics.vmdl_c':None})
        self.assertEqual(physics_resource(archive,'workshop/123/custom'),'maps/custom/world_physics.vmdl_c')
        archive.entries['maps/other/world_physics.vmdl_c']=None
        with self.assertRaises(ValueError):physics_resource(archive,'unrelated')

if __name__=='__main__':unittest.main()
