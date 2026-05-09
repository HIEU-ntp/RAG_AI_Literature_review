import { useState } from 'react';
import { useAuth } from '../contexts/AuthContext';
import { useNavigate, Link } from 'react-router-dom';

export default function Login() {
  const { login, error: authError } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const navigate = useNavigate();

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError('');
    setLoading(true);

    try {
      await login(email, password);
      navigate('/dashboard');
    } catch (err) {
      setError(err.message || 'Failed to login');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="research-app">
      <div className="research-shell">
        <header className="research-header">
          <div>
            <p className="research-eyebrow">Research Discovery Workspace</p>
            <h1>Welcome Back</h1>
          </div>
          <div className="research-header-actions">
            <span className="research-user">Sign in to continue</span>
          </div>
        </header>

        <nav className="research-nav">
          <span className="button button-nav active">Home</span>
          <span className="button button-nav">Topics</span>
          <span className="button button-nav">Research</span>
          <span className="button button-nav">Reviews</span>
        </nav>

        <div className="hero-layout">
          <div className="hero-grid">
            <section className="hero-left">
              <div>
                <p className="hero-kicker">Research Discovery</p>
                <h2 className="hero-title">Search Smarter</h2>
                <p className="hero-copy">
                  Discover academic papers, build literature reviews, and organize your research workflow in one place.
                </p>
              </div>
              <div className="hero-actions">
                <span className="button button-secondary">Semantic Search</span>
                <span className="button button-secondary">Topic Management</span>
              </div>
            </section>

            <section className="hero-right">
              <div className="panel">
                <div className="panel-tight">
                  <div className="panel-heading">
                    <h2>Sign In</h2>
                  </div>
                  
                  {error && <div className="alert alert-error">{error}</div>}
                  {authError && <div className="alert alert-error">{authError}</div>}

                  <form onSubmit={handleSubmit}>
                    <div className="form-stack">
                      <label className="field">
                        <span style={{ display: 'block', marginBottom: '6px', color: '#607473', fontSize: '13px' }}>Email</span>
                        <input
                          type="email"
                          value={email}
                          onChange={(e) => setEmail(e.target.value)}
                          required
                          placeholder="you@example.com"
                          className="field"
                          style={{ marginBottom: '0' }}
                        />
                      </label>

                      <label className="field">
                        <span style={{ display: 'block', marginBottom: '6px', color: '#607473', fontSize: '13px' }}>Password</span>
                        <input
                          type="password"
                          value={password}
                          onChange={(e) => setPassword(e.target.value)}
                          required
                          placeholder="Enter your password"
                          className="field"
                          style={{ marginBottom: '0' }}
                        />
                      </label>

                      <button type="submit" className="button button-primary" disabled={loading}>
                        {loading ? 'Signing in...' : 'Sign In'}
                      </button>
                    </div>
                  </form>

                  <p style={{ marginTop: '16px', textAlign: 'center', color: '#607473', fontSize: '14px' }}>
                    Don't have an account? <Link to="/register" className="link">Create one</Link>
                  </p>
                </div>
              </div>
            </section>
          </div>
        </div>
      </div>
    </div>
  );
}