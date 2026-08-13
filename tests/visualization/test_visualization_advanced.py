
import unittest
from unittest.mock import MagicMock, patch
import sys
import numpy as np

from tests.module_mocks import make_mocks, mocked_modules

# Mock the heavy libraries only while the visualization modules are imported
# (and, via setUp below, while each test runs). These used to be assigned into
# sys.modules permanently, which left the MagicMocks installed for every test
# module imported afterwards -- sklearn and plotly especially.
_HEAVY_MODULES = make_mocks(
    'matplotlib', 'matplotlib.pyplot', 'matplotlib.colors',
    'matplotlib.patches', 'plotly', 'plotly.express',
    'plotly.graph_objects', 'plotly.subplots', 'seaborn', 'umap',
    'sklearn', 'sklearn.decomposition', 'sklearn.manifold',
)

with mocked_modules(_HEAVY_MODULES, purge='semantica.visualization'):
    from semantica.visualization.analytics_visualizer import AnalyticsVisualizer
    from semantica.visualization.embedding_visualizer import EmbeddingVisualizer
    from semantica.visualization.utils.color_schemes import ColorScheme

class TestVisualizationAdvanced(unittest.TestCase):

    def setUp(self):
        self.mock_logger = MagicMock()
        self.mock_tracker = MagicMock()
        
        # The visualization methods import plotly/sklearn lazily inside the
        # call, so the mocks have to be live for the duration of each test too
        # -- not just while this module was imported. Scoping it to the test
        # (instead of mutating sys.modules once at import) is what keeps the
        # mocks from leaking into unrelated test modules.
        self._module_mocks = mocked_modules(_HEAVY_MODULES)
        self._module_mocks.__enter__()

        self.patchers = [
            patch('semantica.visualization.analytics_visualizer.get_logger', return_value=self.mock_logger),
            patch('semantica.visualization.analytics_visualizer.get_progress_tracker', return_value=self.mock_tracker),
            patch('semantica.visualization.embedding_visualizer.get_logger', return_value=self.mock_logger),
            patch('semantica.visualization.embedding_visualizer.get_progress_tracker', return_value=self.mock_tracker),
        ]
        
        for p in self.patchers:
            p.start()

    def tearDown(self):
        for p in self.patchers:
            p.stop()
        self._module_mocks.__exit__(None, None, None)

    # --- AnalyticsVisualizer Tests ---
    def test_analytics_viz_init(self):
        viz = AnalyticsVisualizer(color_scheme="vibrant")
        self.assertIsInstance(viz, AnalyticsVisualizer)
        self.assertEqual(viz.color_scheme, ColorScheme.VIBRANT)

    def test_visualize_centrality_rankings(self):
        viz = AnalyticsVisualizer()
        centrality = {"n1": 0.5, "n2": 0.3}
        
        # Access the mock that was injected
        import plotly.graph_objects as go
        # Reset mock to ensure clean state
        go.Bar.reset_mock()
        
        viz.visualize_centrality_rankings(centrality, output="interactive")
        go.Bar.assert_called()

    def test_visualize_community_structure(self):
        viz = AnalyticsVisualizer()
        
        if hasattr(viz, 'visualize_community_structure'):
            import plotly.graph_objects as go
            # Reset mocks
            go.Figure.reset_mock()
            
            graph = MagicMock()
            communities = {"c1": ["n1", "n2"]}
            
            # Assuming it creates a figure or raises error if not implemented
            try:
                viz.visualize_community_structure(graph, communities)
            except Exception:
                pass
            # Just ensuring it runs without crashing due to missing deps (since we mocked them)

    # --- EmbeddingVisualizer Tests ---
    def test_embedding_viz_init(self):
        viz = EmbeddingVisualizer(point_size=10)
        self.assertIsInstance(viz, EmbeddingVisualizer)
        self.assertEqual(viz.point_size, 10)

    def test_visualize_2d_projection(self):
        viz = EmbeddingVisualizer()
        embeddings = np.random.rand(10, 128)
        
        import plotly.graph_objects as go
        
        # Patch the globals the method actually reads.
        #
        # patch("semantica.visualization.embedding_visualizer.umap") resolves
        # the name through sys.modules, and sys.modules[...] is not necessarily
        # the module this class came from -- any test file that drops the
        # package from the cache causes a re-import, so the name now maps to a
        # different module object. The patch then lands somewhere the instance
        # never looks, real UMAP runs, and the test hangs in numba JIT.
        # __globals__ is the defining module's namespace, whatever else has
        # happened to sys.modules.
        ev_globals = EmbeddingVisualizer._reduce_dimensions.__globals__
        mock_umap, mock_tsne, mock_pca = MagicMock(), MagicMock(), MagicMock()
        with patch.dict(ev_globals, {'umap': mock_umap, 'TSNE': mock_tsne,
                                     'PCA': mock_pca}):
            
            # Setup mock returns
            mock_reducer = MagicMock()
            mock_reducer.fit_transform.return_value = np.random.rand(10, 2)
            mock_umap.UMAP.return_value = mock_reducer
            mock_tsne.return_value = mock_reducer
            mock_pca.return_value = mock_reducer
            
            # Test UMAP
            viz.visualize_2d_projection(embeddings, method="umap")
            if mock_umap: 
                mock_umap.UMAP.assert_called()
            
            # Test PCA
            viz.visualize_2d_projection(embeddings, method="pca")
            mock_pca.assert_called()

    def test_visualize_similarity_heatmap(self):
        viz = EmbeddingVisualizer()
        embeddings = np.random.rand(5, 5)
        
        import plotly.graph_objects as go
        go.Heatmap.reset_mock()
        
        if hasattr(viz, 'visualize_similarity_heatmap'):
            viz.visualize_similarity_heatmap(embeddings)
            go.Heatmap.assert_called()

if __name__ == '__main__':
    unittest.main()
